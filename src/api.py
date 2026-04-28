from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from typing import Optional
from .router import triage
from .gift_finder import find_gift
from .pdp_generator import generate_pdp
from .catalog import CATALOG

app = FastAPI(title="Mumzworld Intelligence")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

_SKU_MAP = {p["sku"]: p for p in CATALOG}


class TriageRequest(BaseModel):
    query: str
    age_months: int
    language: str = "en"


class GiftRequest(BaseModel):
    query: str
    language: str = "en"
    budget_aed: Optional[float] = None
    category: Optional[str] = None


class PDPRequest(BaseModel):
    sku: str
    language: str = "en"
    price_override: Optional[float] = None
    category_override: Optional[str] = None


@app.post("/api/triage")
def api_triage(req: TriageRequest):
    try:
        result = triage(req.query, req.age_months, req.language)
        data = result.model_dump()
        if data["product_skus"]:
            data["product_details"] = [
                {
                    "sku": sku,
                    "name": _SKU_MAP[sku]["name"] if sku in _SKU_MAP else sku,
                    "name_ar": _SKU_MAP[sku].get("name_ar", "") if sku in _SKU_MAP else "",
                    "price_aed": _SKU_MAP[sku]["price_aed"] if sku in _SKU_MAP else None,
                }
                for sku in data["product_skus"]
            ]
        return data
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/gift")
def api_gift(req: GiftRequest):
    try:
        result = find_gift(req.query, req.language, req.budget_aed, req.category)
        return result.model_dump()
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/pdp")
def api_pdp(req: PDPRequest):
    try:
        result = generate_pdp(req.sku, req.language, req.price_override, req.category_override)
        data = result.model_dump()
        data["recommended_details"] = [
            {
                "sku": sku,
                "name": _SKU_MAP[sku]["name"] if sku in _SKU_MAP else sku,
                "name_ar": _SKU_MAP[sku].get("name_ar", "") if sku in _SKU_MAP else "",
                "price_aed": _SKU_MAP[sku]["price_aed"] if sku in _SKU_MAP else None,
                "category": _SKU_MAP[sku].get("category", "") if sku in _SKU_MAP else "",
            }
            for sku in data["recommended_skus"]
            if sku in _SKU_MAP
        ]
        return data
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


app.mount(
    "/",
    StaticFiles(directory=str(Path(__file__).parent.parent / "ui"), html=True),
    name="static",
)
