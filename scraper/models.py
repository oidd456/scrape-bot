"""
Dataclasses for scraped listings.
"""
from dataclasses import dataclass, field
from typing import Optional

@dataclass
class KarmoTier:
    plan_name: Optional[str]
    weekly_price: Optional[float]
    min_term_months: Optional[int]
    weekly_km_included: Optional[int]
    excess_km_rate: Optional[float]

@dataclass
class KarmoListing:
    source: str = "karmo"
    scraped_at: str = ""
    make: Optional[str] = None
    model: Optional[str] = None
    year: Optional[int] = None
    detail_page_url: Optional[str] = None
    availability: Optional[str] = None
    tiers: list = field(default_factory=list)  # list[KarmoTier]

    def to_rows(self) -> list[dict]:
        """Expand tiers into one dict per row."""
        base = {
            "source": self.source,
            "scraped_at": self.scraped_at,
            "make": self.make,
            "model": self.model,
            "year": self.year,
            "detail_page_url": self.detail_page_url,
            "availability": self.availability,
        }
        if not self.tiers:
            return [{**base, "plan_name": None, "weekly_price": None,
                     "min_term_months": None, "weekly_km_included": None,
                     "excess_km_rate": None}]
        return [
            {**base,
             "plan_name": t.plan_name,
             "weekly_price": t.weekly_price,
             "min_term_months": t.min_term_months,
             "weekly_km_included": t.weekly_km_included,
             "excess_km_rate": t.excess_km_rate}
            for t in self.tiers
        ]

@dataclass
class CarbarPlan:
    plan_type: Optional[str]
    weekly_price: Optional[float]
    upfront_fee: Optional[float]
    weeks_advance_payment: Optional[str]
    total_min_cost: Optional[float]
    includes_insurance: bool = False
    includes_rego: bool = False
    includes_servicing: bool = False

@dataclass
class CarbarListing:
    source: str = "carbar"
    scraped_at: str = ""
    make: Optional[str] = None
    model: Optional[str] = None
    year: Optional[int] = None
    body_type: Optional[str] = None
    fuel_type: Optional[str] = None
    transmission: Optional[str] = None
    state: Optional[str] = None
    detail_page_url: Optional[str] = None
    plans: list = field(default_factory=list)  # list[CarbarPlan]

    def to_rows(self) -> list[dict]:
        """Expand plans into one dict per row."""
        base = {
            "source": self.source,
            "scraped_at": self.scraped_at,
            "make": self.make,
            "model": self.model,
            "year": self.year,
            "body_type": self.body_type,
            "fuel_type": self.fuel_type,
            "transmission": self.transmission,
            "state": self.state,
            "detail_page_url": self.detail_page_url,
        }
        if not self.plans:
            return [{**base, "plan_type": None, "weekly_price": None,
                     "upfront_fee": None, "weeks_advance_payment": None,
                     "total_min_cost": None, "includes_insurance": None,
                     "includes_rego": None, "includes_servicing": None}]
        return [
            {**base,
             "plan_type": p.plan_type,
             "weekly_price": p.weekly_price,
             "upfront_fee": p.upfront_fee,
             "weeks_advance_payment": p.weeks_advance_payment,
             "total_min_cost": p.total_min_cost,
             "includes_insurance": p.includes_insurance,
             "includes_rego": p.includes_rego,
             "includes_servicing": p.includes_servicing}
            for p in self.plans
        ]
