"""Tiny standalone FastAPI webhook backend for OddVault Paystack Test-Mode events.

Run locally alongside Streamlit:
    uvicorn src.api.billing_server:app --host 127.0.0.1 --port 8000

Online (Render / Railway / Fly.io):
    uvicorn src.api.billing_server:app --host 0.0.0.0 --port $PORT
"""

from fastapi import FastAPI, Header, HTTPException, Request

from src.core.billing_config import BILLING_TEST_MODE
from src.core.paystack_billing import process_paystack_webhook

app = FastAPI(
    title="OddVault Billing Webhook Service",
    docs_url=None,
    redoc_url=None,
)


@app.get("/health")
def health_check():
    return {"status": "ok", "app": "OddVault", "test_mode": BILLING_TEST_MODE}


@app.post("/webhooks/paystack")
async def paystack_webhook(
    request: Request,
    x_paystack_signature: str = Header(default="", alias="X-Paystack-Signature"),
    paystack_signature: str = Header(default="", alias="Paystack-Signature"),
):
    raw_body = await request.body()
    sig = x_paystack_signature or paystack_signature
    result = process_paystack_webhook(raw_body=raw_body, signature_header=sig)
    if not result.get("ok"):
        raise HTTPException(
            status_code=int(result.get("status_code") or 400),
            detail=result.get("error") or "Webhook rejected",
        )
    return {"status": "ok", "action": result.get("action"), "duplicate": bool(result.get("duplicate"))}
