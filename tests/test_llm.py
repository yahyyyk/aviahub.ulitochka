"""Exercise the assisted path without credentials or network access."""

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'app'))

import inputs
import llm_client
import main
import preparation
from input_adaptation import DECIMAL_FIELDS, MOCK_ASSIGNMENT, MOCK_COLUMNS
from llm_audit import check_result
from llm_flow import run_assisted


def np01():
    return inputs.locate(PROJECT / 'data/parts/NP-01', PROJECT / 'data/common')


def unusual_inputs(folder, files):
    requirements = inputs.csv_rows(files['A02'], 'A02')
    values = inputs.assignment(files['A03'])['fields']
    values['Момент прогноза'] = '2026-11-28T06:00:00Z'
    a02, a03 = folder / 'условия.csv', folder / 'задание.txt'
    with a02.open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=MOCK_COLUMNS.values(), delimiter=';')
        writer.writeheader()
        for row in requirements:
            writer.writerow({alias: row[field].replace('.', ',') if field in DECIMAL_FIELDS else row[field]
                             for field, alias in MOCK_COLUMNS.items()})
    a03.write_text('\n'.join(f'{alias}: {values[field]}' for field, alias in MOCK_ASSIGNMENT.items()), encoding='utf-8')
    return {**files, 'A02': a02, 'A03': a03}, requirements


def load(folder, name):
    return json.loads((folder / name).read_text(encoding='utf-8'))


class InvalidFirstReviews(llm_client.MockClient):
    def __init__(self):
        self.payloads = []

    def ask(self, instruction, data):
        self.payloads.append(data)
        return {} if len(self.payloads) <= 4 else super().ask(instruction, data)


class LLMTests(unittest.TestCase):
    def test_deepseek_json_contract_and_duplicate_keys(self):
        env = {'CNC_LLM_PROVIDER': 'deepseek', 'CNC_LLM_MODEL': 'deepseek-flash', 'CNC_LLM_API_KEY': 'fixture-token'}
        replies = ('{"recheck":[],"findings":[]}', '{"recheck":[],"findings":[],"findings":[]}')

        def fake_open(request, timeout):
            self.assertEqual(request.full_url, 'https://api.deepseek.com/chat/completions')
            self.assertEqual(request.get_header('Authorization'), 'Bearer fixture-token')
            body = json.loads(request.data)
            self.assertEqual(body['thinking'], {'type': 'disabled'})
            self.assertEqual(body['response_format'], {'type': 'json_object'})
            self.assertEqual(body['model'], env['CNC_LLM_MODEL'])
            message = {'content': next(contents)}
            return io.BytesIO(json.dumps({'choices': [{'finish_reason': 'stop', 'message': message}]}).encode())

        contents = iter(replies)
        with patch.dict('os.environ', env, clear=True):
            client = llm_client.Client.from_env()
        with patch.object(client._opener, 'open', side_effect=fake_open):
            self.assertEqual(client.ask('JSON', {}), {'recheck': [], 'findings': []})
            with self.assertRaises(llm_client.InvalidReply):
                client.ask('JSON', {})

    def test_offline_alternate_inputs_and_availability_replay(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict('os.environ', {'CNC_LLM_PROVIDER': 'mock'}, clear=True):
            folder = Path(temporary)
            files, requirements = unusual_inputs(folder, np01())
            first = folder / 'first'
            with patch('llm_client.build_opener', side_effect=AssertionError('unexpected network')):
                result = main.run(files, first, llm_client=llm_client.Client.from_env())
            self.assertEqual(set(result['input_rules']), {'A02', 'A03'})
            journal = load(first, 'llm-audit.json')
            self.assertEqual((journal['mode'], journal['status']), ('mock', 'mock'))
            self.assertEqual(result['job']['moment'].isoformat(), '2026-11-28T09:00:00+03:00')
            h04 = next(row for row in result['chain'] if row['requirement'].startswith('RQ-25'))
            self.assertIn('#1477', h04['geometry'])
            self.assertEqual(h04['operation'], '070 / OP60 · M01')
            self.assertEqual(h04['control'], '10,000–10,015 мм · INS-04')
            self.assertTrue((first / 'cards.pdf').read_bytes().startswith(b'%PDF'))

            availability = inputs.choose(PROJECT / 'data/scenarios', 'NP-01_Учебное_изменение_доступности.csv')
            replay = main.run({**files, 'A10_03': availability}, folder / 'replay', first)
            self.assertEqual(replay['input_rules'], result['input_rules'])
            self.assertEqual(replay['preparation']['status'], 'reused')
            self.assertEqual(len(replay['diff']['changes']), 9)

            route, transitions = load(first, 'route.json'), load(first, 'transitions.json')
            expected = [item['requirement'] for item in transitions['operations']['OP80']['controls']]
            self.assertEqual(len(expected), len(requirements))
            next(card for card in result['cards'] if card['code'] == 'OP80')['controls'].pop()
            transitions['operations']['OP80']['controls'].pop()
            self.assertIn('CONTROL_INPUT_MISMATCH',
                          {issue['code'] for issue in check_result(result, route, transitions, requirements=expected)})

    def test_three_repairs_then_one_clean_calculation(self):
        calls = []

        def calculate(parsed, rules, *, clean=False):
            calls.append(clean)
            return {}, {}, {}

        client = InvalidFirstReviews()
        with patch('llm_flow.check_result', return_value=[]), patch('llm_flow.review_payload', return_value={}):
            _, _, journal = run_assisted(client, np01(), {}, False, calculate)
        self.assertEqual(calls, [False, False, False, False, True])
        self.assertTrue(all('requested' not in payload for payload in client.payloads))
        self.assertEqual((journal['repairs'], journal['restarts']), (3, 1))
        self.assertEqual([attempt['phase'] for attempt in journal['attempts']],
                         ['initial', 'repair', 'repair', 'repair', 'restart'])

    def test_clean_availability_restart_bypasses_cache_and_keeps_comparison(self):
        files = np01()
        availability = inputs.choose(PROJECT / 'data/scenarios', 'NP-01_Учебное_изменение_доступности.csv')
        prepare = preparation.prepare
        preparation_states = []

        def watch_preparation(*args, **kwargs):
            prepared = prepare(*args, **kwargs)
            preparation_states.append(prepared[-1]['status'])
            return prepared

        client = InvalidFirstReviews()
        with tempfile.TemporaryDirectory() as temporary, patch.object(preparation, 'prepare', side_effect=watch_preparation):
            baseline = Path(temporary) / 'baseline'
            main.run(files, baseline)
            destination = baseline.with_name('replay')
            result = main.run({**files, 'A10_03': availability}, destination, baseline, llm_client=client)
            journal = load(destination, 'llm-audit.json')

        self.assertEqual(preparation_states, ['fresh', 'reused', 'reused', 'reused', 'reused', 'fresh'])
        self.assertEqual(result['preparation']['status'], 'fresh')
        self.assertEqual(result['previous_run_id'], 'baseline')
        self.assertEqual(len(result['diff']['changes']), 9)
        self.assertEqual((journal['repairs'], journal['restarts']), (3, 1))
        self.assertEqual(len(client.payloads), 5)
        self.assertTrue(all('requested' not in payload for payload in client.payloads))


if __name__ == '__main__':
    unittest.main()
