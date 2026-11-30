"""Codificação de tuplas em registros de tamanho fixo (struct)."""
import struct


class RecordCodec:
    """Ex.: RecordCodec("<i20s") codifica (int, str) em 24 bytes.

    Textos viram bytes UTF-8 preenchidos com zeros e voltam como str.
    """

    def __init__(self, fmt: str):
        self._struct = struct.Struct(fmt)

    @property
    def size(self) -> int:
        return self._struct.size

    def encode(self, values: tuple) -> bytes:
        return self._struct.pack(
            *(v.encode("utf-8") if isinstance(v, str) else v for v in values)
        )

    def decode(self, raw: bytes) -> tuple:
        return tuple(
            v.rstrip(b"\x00").decode("utf-8") if isinstance(v, bytes) else v
            for v in self._struct.unpack(raw)
        )
