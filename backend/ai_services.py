"""Free, local-first HYDROSENTRY AI assistance.

Text extraction is a transparent multilingual baseline, not a generative LLM.
Image inference is an optional open model loaded locally from Hugging Face.
External corroboration only consumes explicitly configured RSS/Atom feeds.
None of these services can declare a community report true/false or issue warnings.
"""
from __future__ import annotations
import os, re, time, urllib.request, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any

LANG_MARKERS = {
    "ta": re.compile(r"[\u0B80-\u0BFF]"),
    "si": re.compile(r"[\u0D80-\u0DFF]"),
    "en": re.compile(r"[A-Za-z]"),
}
TERMS = {
    "flood": ["flood", "flooding", "inundation", "வெள்ளம்", "வெள்ளநீர்", "நீர்மட்டம்", "ගංවතුර", "ජලගැල්ම"],
    "road": ["road", "street", "highway", "வீதி", "சாலை", "பாதை", "මාර්ගය", "පාර"],
    "house": ["house", "home", "building", "வீடு", "கட்டிடம்", "නිවස", "ගොඩනැගිල්ල"],
    "evacuation": ["evacuate", "trapped", "stranded", "வெளியேற்ற", "சிக்கி", "இடம்பெயர", "ඉවත්", "සිරවී"],
    "rain": ["rain", "rainfall", "மழை", "மழைபெய்து", "වැසි", "වර්ෂාව"],
}

def detect_language(text: str) -> str:
    counts = {k: len(p.findall(text)) for k, p in LANG_MARKERS.items()}
    if not any(counts.values()): return "unknown"
    return max(counts, key=counts.get)

def analyse_text(text: str) -> dict[str, Any]:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean: raise ValueError("Report text is empty")
    low = clean.casefold()
    found = [label for label, words in TERMS.items() if any(w.casefold() in low for w in words)]
    flood_terms = TERMS["flood"]
    flood_mentioned = any(w.casefold() in low for w in flood_terms)
    # Conservative triage: text alone is not enough to confirm an event.
    return {
        "language": detect_language(clean),
        "topics": found,
        "possible_flood_related": flood_mentioned or "rain" in found,
        "potential_impacts": [x for x in ("road", "house", "evacuation") if x in found],
        "assessment": "REQUIRES_CORROBORATION" if flood_mentioned else "REVIEW_REQUIRED",
        "method": "multilingual_keyword_baseline_v1",
        "disclaimer": "Automated text triage only; not a verified flood report, forecast, or official warning.",
    }

def analyse_image(image_bytes: bytes) -> dict[str, Any]:
    """Run configured image provider. Roboflow is optional and always human-review only."""
    if not image_bytes:
        raise ValueError("Image is empty")

    provider = os.getenv("HYDROSENTRY_IMAGE_PROVIDER", "local").strip().casefold()
    if provider == "roboflow":
        return analyse_image_roboflow(image_bytes)
    if provider != "local":
        raise RuntimeError("Unsupported HYDROSENTRY_IMAGE_PROVIDER. Use 'roboflow' or 'local'.")

    try:
        from PIL import Image
        from transformers import pipeline
        import io
    except ImportError as exc:
        raise RuntimeError("Image AI is not installed. Install backend/requirements-ai-image.txt first.") from exc
    # Lazy cache avoids loading a large model until a photo is actually analysed.
    global _IMAGE_PIPE
    try: _IMAGE_PIPE
    except NameError: _IMAGE_PIPE = None
    if _IMAGE_PIPE is None:
        model_id = os.getenv("HYDROSENTRY_IMAGE_MODEL", "prithivMLmods/Flood-Image-Detection")
        _IMAGE_PIPE = pipeline("image-classification", model=model_id, device=-1)
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    predictions = _IMAGE_PIPE(image, top_k=2)
    best = predictions[0]
    label = str(best["label"])
    score = float(best["score"])
    is_flood = "flood" in label.casefold()
    return {
        "label": label, "confidence": round(score, 4),
        "possible_flood_scene": is_flood,
        "assessment": "REQUIRES_CORROBORATION" if is_flood and score >= 0.70 else "HUMAN_REVIEW_REQUIRED",
        "model": os.getenv("HYDROSENTRY_IMAGE_MODEL", "prithivMLmods/Flood-Image-Detection"),
        "disclaimer": "Model output is an image classification aid; it cannot establish water depth, road safety, location, date, or truth of a report.",
    }

def analyse_image_roboflow(image_bytes: bytes) -> dict[str, Any]:
    """Run the hosted Roboflow Workflow using its lightweight REST API.

    No inference SDK or local model is installed. The image is sent as base64
    directly to Roboflow; the API key remains server-side.
    """
    import base64
    import json
    from urllib.error import HTTPError, URLError

    api_key = os.getenv("ROBOFLOW_API_KEY", "").strip()
    workspace = os.getenv("ROBOFLOW_WORKSPACE", "hydrosentry").strip()
    workflow_id = os.getenv(
        "ROBOFLOW_WORKFLOW_ID",
        "hydrosentry-photo-review-1796195256281",
    ).strip()
    api_url = os.getenv("ROBOFLOW_API_URL", "https://serverless.roboflow.com").rstrip("/")

    if not api_key:
        raise RuntimeError("Roboflow image analysis is not configured. Set ROBOFLOW_API_KEY in the backend environment.")
    if not workspace or not workflow_id:
        raise RuntimeError("Roboflow workspace and workflow ID must be configured.")
    if not image_bytes:
        raise ValueError("Image is empty")
    if len(image_bytes) > 4 * 1024 * 1024:
        raise ValueError("Image is too large for the hosted Roboflow workflow request (4 MB limit).")

    endpoint = f"{api_url}/{workspace}/workflows/{workflow_id}"
    payload = {
        "api_key": api_key,
        "inputs": {
            "image": {
                "type": "base64",
                "value": base64.b64encode(image_bytes).decode("ascii"),
            }
        },
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read(1200).decode("utf-8", errors="replace")
        raise RuntimeError(f"Roboflow HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"Roboflow inference unavailable: {type(exc).__name__}: {exc}") from exc

    return {
        "provider": "roboflow",
        "workspace": workspace,
        "workflow_id": workflow_id,
        "assessment": "HUMAN_REVIEW_REQUIRED",
        "status": "ANALYSED",
        "workflow_result": result,
        "disclaimer": (
            "Roboflow Workflow output is an image-analysis aid only. Scores describe "
            "the model's image interpretation, not the probability that a flood event "
            "occurred. This result does not establish location, date, water depth, "
            "damage, road passability, or report truth. Human review is required."
        ),
    }


def fetch_feed_evidence(query: str, max_age_hours: int = 72) -> list[dict[str, str]]:
    """Fetch only administrator-configured RSS/Atom URLs; no website scraping."""
    urls = [u.strip() for u in os.getenv("HYDROSENTRY_EVIDENCE_FEEDS", "").split(",") if u.strip()]
    if not urls: return []
    terms = [t.casefold() for t in re.findall(r"[\w\u0B80-\u0BFF\u0D80-\u0DFF]+", query) if len(t) > 2]
    now = time.time(); hits = []
    for url in urls[:8]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "HYDROSENTRY/1.0 (evidence feed reader)"})
            with urllib.request.urlopen(req, timeout=8) as response:
                data = response.read(1_500_000)
            root = ET.fromstring(data)
            for item in root.findall(".//item")[:100]:
                title = (item.findtext("title") or "").strip()
                desc = re.sub("<[^>]+>", " ", item.findtext("description") or "")[:1200]
                link = (item.findtext("link") or "").strip()
                pub = item.findtext("pubDate") or ""
                hay = (title + " " + desc).casefold()
                if not terms or not any(t in hay for t in terms): continue
                try:
                    age = (now - parsedate_to_datetime(pub).timestamp()) / 3600 if pub else 99999
                except Exception: age = 99999
                if age <= max_age_hours:
                    hits.append({"source": url, "title": title, "link": link, "published": pub, "match": "keyword_overlap"})
            # Atom feeds
            ns = {"a": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//a:entry", ns)[:100]:
                title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip()
                summary = (entry.findtext("a:summary", default="", namespaces=ns) or "").strip()
                hay = (title + " " + summary).casefold()
                if terms and any(t in hay for t in terms):
                    link_el = entry.find("a:link", ns)
                    hits.append({"source": url, "title": title, "link": link_el.get("href", "") if link_el is not None else "", "published": entry.findtext("a:updated", default="", namespaces=ns), "match": "keyword_overlap"})
        except Exception:
            continue
    return hits[:30]
