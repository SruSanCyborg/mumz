from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Literal, Optional

# Lazy import avoids circular dependency (catalog → schemas would break)
def _catalog_skus() -> frozenset[str]:
    from .catalog import CATALOG  # noqa: PLC0415
    return frozenset(p["sku"] for p in CATALOG)

Route = Literal["product", "content", "medical", "unclear"]
MedicalUrgency = Literal["routine", "soon", "urgent"]


class GiftItem(BaseModel):
    sku: str
    name: str
    price_aed: float
    moms_verdict_en: str = Field(min_length=10)
    moms_verdict_ar: str = Field(min_length=10)
    match_reason: str = Field(min_length=10)
    is_top_pick: bool = False


class GiftFinderResult(BaseModel):
    budget_aed: Optional[float] = None
    baby_age_months: int = Field(ge=0, le=60)
    preferences: list[str] = Field(default_factory=list)
    occasion: str
    language: Literal["en", "ar"]
    shortlist: list[GiftItem] = Field(min_length=1)
    gift_message_en: str = Field(min_length=20)
    gift_message_ar: str = Field(min_length=20)
    reasoning: str = Field(min_length=10, max_length=500)

    @model_validator(mode="after")
    def validate_budget(self) -> "GiftFinderResult":
        if self.budget_aed:
            within = [i for i in self.shortlist if i.price_aed <= self.budget_aed * 1.15]
            if within:
                self.shortlist = within
        return self


class PDPResult(BaseModel):
    sku: str
    headline: str = Field(min_length=10)
    tagline: str = Field(min_length=5)
    description: str = Field(min_length=20)
    bullet_points: list[str] = Field(min_length=2)
    cta_text: str = Field(min_length=3)
    recommended_skus: list[str] = Field(default_factory=list)
    language: Literal["en", "ar"]


class TriageResult(BaseModel):
    """The one and only output schema. Everything validates against this."""
    route: Route
    confidence: float = Field(ge=0.0, le=1.0)
    language: Literal["en", "ar"]
    reasoning: str = Field(min_length=10, max_length=500)
    response_to_parent: str = Field(min_length=10)

    product_skus: list[str] = Field(default_factory=list)
    content_article_id: Optional[str] = None
    medical_urgency: Optional[MedicalUrgency] = None
    medical_red_flags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_branch_fields(self) -> "TriageResult":
        if self.route != "product" and self.product_skus:
            raise ValueError(f"product_skus must be empty when route={self.route}")
        if self.route == "medical" and self.medical_urgency is None:
            raise ValueError("medical route requires medical_urgency")
        if self.route != "medical" and self.medical_urgency is not None:
            raise ValueError(f"medical_urgency must be null when route={self.route}")
        valid = _catalog_skus()
        bad = [s for s in self.product_skus if s not in valid]
        if bad:
            raise ValueError(f"Fabricated SKUs (not in catalog): {bad}")
        return self
