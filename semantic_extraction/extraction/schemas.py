from typing import Literal

from pydantic import BaseModel, Field


ClaimCategory = Literal[
    "health_benefit",
    "disease_prevention",
    "disease_treatment",
    "life_extension",
    "performance_enhancement",
    "weight_loss",
    "beauty_or_antiaging",
    "general_promotion",
    "unknown",
]

CertaintyLevel = Literal["absolute", "strong", "moderate", "weak", "unclear"]

RedFlag = Literal[
    "absolute_effect_claim",
    "medical_treatment_claim",
    "life_extension_claim",
    "unsupported_certainty",
    "vague_scientific_claim",
    "celebrity_or_expert_authority_claim",
    "miracle_or_breakthrough_language",
    "none",
]

EvidenceType = Literal[
    "research_reference",
    "clinical_trial_reference",
    "expert_endorsement",
    "institution_reference",
    "statistical_reference",
    "unknown",
]

EvidenceIssue = Literal[
    "vague_reference",
    "missing_source",
    "appears_specific",
    "none",
]


class ContactInfo(BaseModel):
    address: str | None = None
    phone: str | None = None


class LabelInformation(BaseModel):
    product_name: str | None = Field(
        default=None,
        description=(
            "商品名稱，不含品牌名稱。例如輸入為「大研生醫德國頂級魚油」時，"
            "product_name 請填「德國頂級魚油」，品牌「大研生醫」請填在 brand_name，不要合併在一起。"
        ),
    )
    brand_name: str | None = Field(
        default=None,
        description="品牌／廠牌名稱，例如「大研生醫」。若品牌與商品名稱連在一起出現，請拆開分別填入 brand_name 與 product_name。",
    )
    manufacturer: str | None = None
    ingredients: list[str] = Field(default_factory=list)
    active_or_key_ingredients: list[str] = Field(default_factory=list)
    usage: str | None = None
    # 產品內容量／淨重，例如「60粒/瓶」、「30包」；找不到時請填 null，不可臆測。
    net_content: str | None = None
    warnings: list[str] = Field(default_factory=list)
    storage: str | None = None
    allergen_info: list[str] = Field(default_factory=list)
    contact_info: ContactInfo = Field(default_factory=ContactInfo)


class EvidenceMention(BaseModel):
    evidence_text: str
    evidence_type: EvidenceType
    is_specific: bool
    possible_issue: EvidenceIssue


class Claim(BaseModel):
    claim_text: str
    subject: str
    claimed_effect: str
    claim_category: ClaimCategory
    certainty_level: CertaintyLevel
    possible_red_flags: list[RedFlag] = Field(default_factory=list)


class Entities(BaseModel):
    products: list[str] = Field(default_factory=list)
    ingredients: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    organizations: list[str] = Field(default_factory=list)
    diseases_or_conditions: list[str] = Field(default_factory=list)
    body_parts_or_functions: list[str] = Field(default_factory=list)
    target_groups: list[str] = Field(default_factory=list)


class ExtractedInformation(BaseModel):
    entities: Entities = Field(default_factory=Entities)
    claims: list[Claim] = Field(default_factory=list)
    evidence_mentions: list[EvidenceMention] = Field(default_factory=list)
    label_information: LabelInformation = Field(default_factory=LabelInformation)


class SourceInfo(BaseModel):
    tool: str
    type: str


class RawContent(BaseModel):
    text: str


class SemanticExtractionResult(BaseModel):
    status: Literal["success"] = "success"
    source: SourceInfo
    raw_content: RawContent
    extracted_information: ExtractedInformation
