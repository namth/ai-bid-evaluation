"""Enum dùng chung cho model và schema (docs/06). Giá trị `UPPER_SNAKE` (docs/09)."""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "ADMIN"
    CHUYEN_VIEN = "CHUYEN_VIEN"
    LANH_DAO = "LANH_DAO"


class PackageStatus(StrEnum):
    DRAFT = "DRAFT"
    PROCESSING = "PROCESSING"
    EXPERT_REVIEW = "EXPERT_REVIEW"
    LEADER_REVIEW = "LEADER_REVIEW"
    COMPLETED = "COMPLETED"


class DocumentKind(StrEnum):
    HSMT = "HSMT"
    EHSDT = "EHSDT"
    EHSDT_CLARIFICATION = "EHSDT_CLARIFICATION"
    KB = "KB"


class DocumentStatus(StrEnum):
    UPLOADED = "UPLOADED"
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"


class TextSource(StrEnum):
    PDF_TEXT = "PDF_TEXT"
    OCR = "OCR"


class ChunkScope(StrEnum):
    PACKAGE = "PACKAGE"
    KB = "KB"


class KbType(StrEnum):
    LAW = "LAW"
    DECREE = "DECREE"
    CIRCULAR = "CIRCULAR"
    INTERNAL = "INTERNAL"


class KbStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"


class CriteriaForm(StrEnum):
    MAU_01 = "MAU_01"
    MAU_02 = "MAU_02"
    MAU_02B = "MAU_02B"


class CriterionKind(StrEnum):
    QUALITATIVE = "QUALITATIVE"
    QUANTITATIVE = "QUANTITATIVE"
    GROUP = "GROUP"


class AiResult(StrEnum):
    DAT = "DAT"
    KHONG_DAT = "KHONG_DAT"
    CAN_LAM_RO = "CAN_LAM_RO"
    PENDING = "PENDING"


class ExpertResult(StrEnum):
    DAT = "DAT"
    KHONG_DAT = "KHONG_DAT"


class ToolOrigin(StrEnum):
    AGENT = "AGENT"
    FORMULA = "FORMULA"


class StepType(StrEnum):
    CONVERT = "CONVERT"
    READ_BATCH = "READ_BATCH"
    OCR_PAGE = "OCR_PAGE"
    EMBED_BATCH = "EMBED_BATCH"
    EVALUATE = "EVALUATE"
    EXPORT = "EXPORT"


class StepQueue(StrEnum):
    HEAVY = "HEAVY"
    LLM = "LLM"


class StepStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    LOI = "LOI"


class PiiKind(StrEnum):
    CCCD = "CCCD"
    PHONE = "PHONE"
    EMAIL = "EMAIL"


class LlmRole(StrEnum):
    CHAT = "CHAT"
    VISION = "VISION"
    EMBEDDING = "EMBEDDING"
