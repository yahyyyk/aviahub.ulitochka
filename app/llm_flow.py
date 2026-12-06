"""Normalize unusual inputs and review a calculation without modifying the planner."""

from zipfile import BadZipFile

import inputs
from input_adaptation import DECIMAL_FIELDS, apply_rule, prompt_data, source_for
from llm_audit import check_result, review_payload
from llm_client import InvalidReply, LLMError


MAX_REPAIRS = 3
MAX_RESTARTS = 1
INPUTS = ('A02', 'A03')
NORMALIZE = (
    'Подбери правила чтения только для запрошенных файлов. Используй ожидаемую схему '
    'из expected_rule и ссылки на реальные заголовки или строки. Не додумывай размеры, '
    'допуски, поля задания и ссылки. Пример JSON для одного поля A03: '
    '{"rules":{"A03":{"fields":{"Материал":{"line":5,"value":"EN AW-6082 T6"}}}}}. '
    'В ответе заполни все поля ожидаемой схемы для каждого запрошенного файла.'
)
REVIEW = (
    'Проверь согласованность расчёта по приложенному JSON: назначения, доступность, '
    'соответствие размеров и документов. Остановка маршрута из-за оборудования и '
    'операция на решение технолога являются корректными результатами. '
    'Предлагай повторное извлечение из A02 или A03 только если видишь ошибку чтения. '
    'По глухим отверстиям опирайся на проверенные оси, диаметры и глубины из blind_holes. '
    'При остановке укажи, какие сведения по операции, установу или инструменту нужны технологу. '
    'Не предполагай наличие оборудования или режима, которых нет в расчёте. '
    'Не изменяй ограничения, риск или технологический маршрут. '
    'Верни JSON {"recheck":[],"findings":[]} или перечисли в recheck коды файлов '
    'и дай до трёх коротких конкретных замечаний в findings. При отсутствии проблем оставь оба списка пустыми.'
)


def native(code, path):
    return inputs.csv_rows(path, code) if code == 'A02' else inputs.assignment(path)


def read_saved(files, rules):
    return {code: (apply_rule(code, source_for(code, files[code]), rules[code])
                   if code in rules else native(code, files[code])) for code in INPUTS}


def input_issue(parsed):
    requirements = parsed['A02']
    if {row['part_id'] for row in requirements} != {parsed['A03']['part_id']}:
        return 'После извлечения обозначения детали в A02 и A03 не совпадают', set(INPUTS)
    identifiers = [row['requirement_id'] for row in requirements]
    if not all(identifiers) or len(identifiers) != len(set(identifiers)):
        return 'После извлечения в A02 пустые или повторяющиеся идентификаторы требований', {'A02'}
    return '', set()


def review_reply(answer):
    targets = answer.get('recheck')
    findings = answer.get('findings')
    if (set(answer) != {'recheck', 'findings'} or not isinstance(targets, list)
            or any(not isinstance(code, str) or code not in INPUTS for code in targets)
            or len(targets) > 2 or not isinstance(findings, list) or len(findings) > 3
            or any(not isinstance(item, str) or not item.strip() or len(item) > 240 for item in findings)):
        raise InvalidReply('Финальная проверка LLM вернула некорректный JSON')
    return set(targets), [item.strip() for item in findings]


def input_rules(client, evidence, targets, error):
    answer = client.ask(NORMALIZE, {
        'requested': sorted(targets),
        'previous_issue': error,
        'files': {code: prompt_data(code, evidence[code]) for code in sorted(targets)},
    })
    rules = answer.get('rules')
    if set(answer) != {'rules'} or not isinstance(rules, dict) or set(rules) != set(targets):
        raise InvalidReply('LLM не вернула правила для запрошенных входов')
    return rules


def run_assisted(client, files, saved_rules, compare, calculate):
    """Return the checked calculation, validated input rules and a run journal."""
    regular, evidence = {}, {}
    for code in INPUTS:
        try:
            parsed = native(code, files[code])
            if code == 'A02' and any(',' in row[field] or '−' in row[field]
                                     for row in parsed for field in DECIMAL_FIELDS):
                evidence[code] = source_for(code, files[code])
            else:
                regular[code] = parsed
        except (ValueError, KeyError, BadZipFile):
            evidence[code] = source_for(code, files[code])
    if compare and set(evidence) != set(saved_rules):
        raise ValueError('Для сравнения нужны те же правила чтения нестандартных входов, что в исходном прогоне')

    mock = client.provider == 'mock'
    journal = {'provider': client.provider, 'model': client.model, 'mode': 'mock' if mock else 'api',
               'status': 'mock' if mock else 'verified',
               'repairs': 0, 'restarts': 0, 'notices': [], 'attempts': []}
    rules = dict(saved_rules) if compare else {}
    repairable = set(evidence) - set(rules)
    targets = set(repairable)
    feedback = ''
    checked = None

    # One initial attempt, three bounded repairs, then one clean attempt.
    for number in range(1 + MAX_REPAIRS + MAX_RESTARTS):
        clean = number > MAX_REPAIRS
        if clean:
            journal['restarts'] += 1
            rules = dict(saved_rules) if compare else {}
            targets = set(repairable)
            feedback = ''
        elif number:
            journal['repairs'] += 1
        audit = {'attempt': number + 1, 'phase': 'restart' if clean else 'repair' if number else 'initial',
                 'files': sorted(targets), 'calculated': False}
        journal['attempts'].append(audit)
        try:
            if targets:
                rules.update(input_rules(client, evidence, targets, feedback))
        except InvalidReply as error:
            feedback = str(error)
            audit.update(status='repair', detail=feedback)
            continue

        normalized = dict(regular)
        try:
            for code, source in evidence.items():
                normalized[code] = apply_rule(code, source, rules[code])
        except ValueError as error:
            feedback = f'{code}: {error}'[:500]
            audit.update(status='repair', detail=feedback)
            targets = {code} & repairable
            if not targets:
                raise ValueError(feedback) from None
            continue

        feedback, inconsistent = input_issue(normalized)
        if inconsistent:
            targets = inconsistent & repairable
            audit.update(status='repair', detail=feedback)
            if not targets:
                raise ValueError(feedback)
            continue
        checked = calculate(normalized, rules, clean=True) if clean else calculate(normalized, rules)
        audit['calculated'] = True
        result, route, transitions = checked[:3]
        issues = check_result(result, route, transitions, requirements=normalized['A02'])
        if issues:
            feedback = ' '.join(issue['message'] for issue in issues)[:500]
            raise ValueError(f'Расчёт не прошёл локальную проверку. {feedback}')

        try:
            recheck, findings = review_reply(client.ask(REVIEW, review_payload(result, issues)))
        except InvalidReply as error:
            feedback = str(error)
            targets = set()
            audit.update(status='repair', detail=feedback)
            continue
        except LLMError as error:
            audit['status'] = 'unavailable'
            journal.update(status='unavailable', notices=[str(error)])
            break
        targets = recheck & repairable
        if targets:
            feedback = ' '.join(findings)[:500] or 'Финальная проверка просит сверить чтение указанных файлов'
            audit.update(status='repair', detail=feedback)
            continue
        journal['status'] = 'review' if findings or recheck else 'mock' if mock else 'verified'
        journal['notices'] = findings or ([f'Модель просит проверить: {", ".join(sorted(recheck))}'] if recheck else [])
        audit['status'] = journal['status']
        return checked, rules, journal
    else:
        raise ValueError(f'LLM: после трёх исправлений и одной попытки чистого запуска требуется проверка технолога. {feedback}')

    # A provider outage cannot turn a successful local check into a confirmed LLM review.
    return checked, rules, journal
