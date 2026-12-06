"""Read the DiSco DAT layout used by the supplied oscilloscope recordings."""

from array import array
from dataclasses import dataclass
from math import isfinite
from os import fstat
from pathlib import Path
from struct import Struct, unpack_from
from sys import byteorder


MAX_DAT_BYTES = 64 * 1024 * 1024
DAT_SIGNATURE = b"\xa0\x7b\x3b\x00"
CHANNEL_BLOCK_OFFSET = 15_236
CHANNEL_SECTION = b"\x01\x09\x00\x00\x00\x00\x00\x00\x00"
CHANNEL_BLOCK = Struct("<BII")
CHANNEL_TAGS = {"A": 0xA1, "B": 0xA2}
SAMPLE_BYTES = 8
DAT_TRAILER = b"\x00" * 5

# The DiSco screenshots identify these three codes by the displayed sample period.
SAMPLE_PERIODS_US = {50: 50, 54: 10, 55: 9}


class DatFormatError(ValueError):
    """The file does not match the supported DiSco DAT layout."""


@dataclass(frozen=True)
class DatRecording:
    sample_rate_hz: float | None
    sample_period_us: float | None
    channels: dict[str, array]
    sample_count: int
    timebase_code: int


def read_dat(path: Path, *, sample_period_us: float | None = None) -> DatRecording:
    """Read A/B voltages. Unknown timebase codes require an explicit period for time data."""
    with path.open("rb") as stream:
        file_size = fstat(stream.fileno()).st_size
        if file_size > MAX_DAT_BYTES:
            raise DatFormatError("Размер DAT превышает 64 МиБ.")

        header = stream.read(CHANNEL_BLOCK_OFFSET)
        if not header.startswith(DAT_SIGNATURE):
            raise DatFormatError("Поддерживаются DAT-записи осциллографа DiSco из комплекта задания.")
        if len(header) != CHANNEL_BLOCK_OFFSET:
            raise DatFormatError("Заголовок DAT обрывается до блока отсчётов.")
        if not header.endswith(CHANNEL_SECTION) or header[16] != 1 or header[17] not in (0, 1):
            raise DatFormatError("Неподдерживаемая структура каналов DiSco DAT.")

        timebase_code = unpack_from("<H", header, 18)[0]
        period = SAMPLE_PERIODS_US.get(timebase_code) if sample_period_us is None else sample_period_us
        sample_rate_hz = None
        if period is not None:
            if not isfinite(period) or period <= 0:
                raise DatFormatError("Период дискретизации должен быть конечным положительным числом в микросекундах.")
            sample_rate_hz = 1_000_000 / period
            if not isfinite(sample_rate_hz):
                raise DatFormatError("Слишком малый период дискретизации.")

        channels = {}
        channel_names = ("A", "B") if header[17] else ("A",)
        for name in channel_names:
            block_offset = stream.tell()
            block_header = stream.read(CHANNEL_BLOCK.size)
            if len(block_header) != CHANNEL_BLOCK.size:
                raise DatFormatError(f"Обрывается заголовок канала {name}.")
            tag, block_size, sample_count = CHANNEL_BLOCK.unpack(block_header)
            if tag != CHANNEL_TAGS[name] or sample_count == 0:
                raise DatFormatError(f"Неверный заголовок канала {name}.")
            if block_size != CHANNEL_BLOCK.size + SAMPLE_BYTES * sample_count:
                raise DatFormatError(f"Размер блока канала {name} не совпадает с числом отсчётов.")
            if block_offset + block_size > file_size - len(DAT_TRAILER):
                raise DatFormatError(f"Обрываются отсчёты канала {name} или завершающие байты DAT.")
            if name == "B" and sample_count != len(channels["A"]):
                raise DatFormatError("Каналы A и B содержат разное число отсчётов.")

            voltages = array("d")
            try:
                voltages.fromfile(stream, sample_count)
            except EOFError as error:
                raise DatFormatError(f"Обрываются отсчёты канала {name}.") from error
            if byteorder == "big":
                voltages.byteswap()
            if not all(map(isfinite, voltages)):
                raise DatFormatError(f"Канал {name} содержит нечисловое или бесконечное напряжение.")
            channels[name] = voltages

        if stream.read(len(DAT_TRAILER) + 1) != DAT_TRAILER:
            raise DatFormatError("Повреждены завершающие байты DiSco DAT.")

    return DatRecording(
        sample_rate_hz=sample_rate_hz,
        sample_period_us=period,
        channels=channels,
        sample_count=len(channels["A"]),
        timebase_code=timebase_code,
    )
