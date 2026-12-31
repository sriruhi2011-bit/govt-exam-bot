# ai_engine.py

import requests
import json
import time
import hashlib
from typing import Optional, Dict, Any

from config.settings import (
    GEMINI_API_KEY, GROQ_API_KEY,
    CEREBRAS_API_KEY, OPENROUTER_API_KEY,
    AI_TIMEOUT_SECONDS
)
from config.logger import setup_logger

logger = setup_logger("ai_engine")


class AIEngine:

    def __init__(self):
        # In-memory cache to reduce duplicate AI calls within the same process run
        # Keyed by (provider identity + prompt hash + temperature + max_tokens)
        self._cache: Dict[str, Optional[str]] = {}
        from config.settings import (
            GEMINI_API_KEY, GEMINI_API_KEY_2, GROQ_API_KEY,
            CEREBRAS_API_KEY, OPENROUTER_API_KEY
        )

        self.providers = []
        gemini_fallbacks = self._discover_gemini_models(GEMINI_API_KEY or GEMINI_API_KEY_2)
        if not gemini_fallbacks:
            gemini_fallbacks = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro", "gemini-2.0-flash"]

        if GEMINI_API_KEY and "PASTE_" not in GEMINI_API_KEY and "YOUR_" not in GEMINI_API_KEY and len(GEMINI_API_KEY) > 10:
            self.providers.append({
                "name": "Gemini-1",
                "type": "gemini",
                "key": GEMINI_API_KEY,
                "model": gemini_fallbacks[0],
                "fallback_models": gemini_fallbacks,
                "model_idx": 0,
                "url": "https://generativelanguage.googleapis.com/v1beta/models/",
                "rpm": 15,
                "fails": 0
            })
            logger.info(f"  Provider added: Google Gemini Key 1 ({gemini_fallbacks[0]})")

        if GEMINI_API_KEY_2 and "PASTE_" not in GEMINI_API_KEY_2 and "YOUR_" not in GEMINI_API_KEY_2 and len(GEMINI_API_KEY_2) > 10:
            self.providers.append({
                "name": "Gemini-2",
                "type": "gemini",
                "key": GEMINI_API_KEY_2,
                "model": gemini_fallbacks[0],
                "fallback_models": gemini_fallbacks,
                "model_idx": 0,
                "url": "https://generativelanguage.googleapis.com/v1beta/models/",
                "rpm": 15,
                "fails": 0
            })
            logger.info(f"  Provider added: Google Gemini Key 2 ({gemini_fallbacks[0]})")

        if not self.providers:
            if GROQ_API_KEY and "PASTE_" not in GROQ_API_KEY and "YOUR_" not in GROQ_API_KEY and len(GROQ_API_KEY) > 10:
                self.providers.append({
                    "name": "Groq",
                    "type": "openai",
                    "key": GROQ_API_KEY,
                    "model": "llama-3.3-70b-versatile",
                    "fallback_models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
                    "model_idx": 0,
                    "url": "https://api.groq.com/openai/v1/chat/completions",
                    "rpm": 25,
                    "fails": 0
                })
                logger.info("  Provider added: Groq (llama-3.3-70b-versatile)")

            if CEREBRAS_API_KEY and "PASTE_" not in CEREBRAS_API_KEY and "YOUR_" not in CEREBRAS_API_KEY and len(CEREBRAS_API_KEY) > 10:
                self.providers.append({
                    "name": "Cerebras",
                    "type": "openai",
                    "key": CEREBRAS_API_KEY,
                    "model": "llama3.1-70b",
                    "fallback_models": ["llama3.1-70b", "llama3.1-8b"],
                    "model_idx": 0,
                    "url": "https://api.cerebras.ai/v1/chat/completions",
                    "rpm": 25,
                    "fails": 0
                })
                logger.info("  Provider added: Cerebras")

            if OPENROUTER_API_KEY and "PASTE_" not in OPENROUTER_API_KEY and "YOUR_" not in OPENROUTER_API_KEY and len(OPENROUTER_API_KEY) > 10:
                self.providers.append({
                    "name": "OpenRouter",
                    "type": "openai",
                    "key": OPENROUTER_API_KEY,
                    "model": "meta-llama/llama-3.3-70b-instruct:free",
                    "fallback_models": ["meta-llama/llama-3.3-70b-instruct:free"],
                    "model_idx": 0,
                    "url": "https://openrouter.ai/api/v1/chat/completions",
                    "rpm": 15,
                    "fails": 0
                })
                logger.info("  Provider added: OpenRouter")

        if not self.providers:
            logger.warning("No AI API key configured; AI Engine running in offline fallback mode.")

        self.current_provider_index = 0
        self.last_request_time = 0
        logger.info(f"AI Engine ready with {len(self.providers)} provider(s)")

    def _discover_gemini_models(self, api_key: str):
        """Query Gemini v1beta/models to get currently supported generateContent models."""
        if not api_key or len(api_key) <= 10:
            return []
        try:
            r = requests.get(
                f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}",
                timeout=8,
            )
            if r.status_code == 200:
                models = []
                for m in r.json().get("models", []):
                    methods = m.get("supportedGenerationMethods", [])
                    name = m.get("name", "").replace("models/", "")
                    if "generateContent" in methods and "gemini" in name and "embedding" not in name and "tts" not in name:
                        models.append(name)
                # Prefer 2.5 flash / flash-lite / pro first
                preferred = [m for m in ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro"] if m in models]
                rest = [m for m in models if m not in preferred and "flash" in m]
                ordered = (preferred + rest)[:5]
                if ordered:
                    logger.info(f"  Discovered active Gemini models: {ordered}")
                    return ordered
        except Exception:
            pass
        return []

    def _get_provider(self):
        return self.providers[self.current_provider_index]

    def _switch_provider(self):
        old = self.providers[self.current_provider_index]["name"]
        self.current_provider_index = (self.current_provider_index + 1) % len(self.providers)
        new = self.providers[self.current_provider_index]["name"]
        logger.info(f"  Switching: {old} -> {new}")

    def _smart_delay(self):
        provider = self._get_provider()
        rpm = provider.get("rpm", 15)
        min_delay = 60.0 / rpm + 0.5
        elapsed = time.time() - self.last_request_time
        if elapsed < min_delay:
            time.sleep(min_delay - elapsed)
        self.last_request_time = time.time()

    def _try_next_model(self, provider):
        fallbacks = provider.get("fallback_models", [])
        idx = provider.get("model_idx", 0) + 1
        if idx < len(fallbacks):
            provider["model_idx"] = idx
            provider["model"] = fallbacks[idx]
            logger.warning(f"  Model fallback for {provider['name']}: switching to '{provider['model']}'")
            return True
        return False

    def _call_gemini(self, provider, prompt, temperature, max_tokens, images_b64=None):
        url = provider["url"] + provider["model"] + ":generateContent?key=" + provider["key"]
        parts = [{"text": prompt}]
        if images_b64:
            for b64 in images_b64:
                parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64}})
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens}
        }
        response = requests.post(url, headers={"Content-Type": "application/json"}, json=payload, timeout=max(AI_TIMEOUT_SECONDS, 45 if images_b64 else AI_TIMEOUT_SECONDS))
        if response.status_code == 200:
            result = response.json()
            try:
                return result["candidates"][0]["content"]["parts"][0]["text"].strip()
            except (KeyError, IndexError):
                return None
        elif response.status_code == 429:
            return "RATE_LIMITED"
        elif response.status_code in [401, 403]:
            logger.error(f"  Gemini auth error {response.status_code}: {response.text}")
            return "AUTH_ERROR"
        elif response.status_code == 404:
            logger.error(f"  Gemini error 404 for model '{provider['model']}': {response.text[:200]}")
            if self._try_next_model(provider):
                return self._call_gemini(provider, prompt, temperature, max_tokens)
            return "AUTH_ERROR"
        else:
            logger.error(f"  Gemini error {response.status_code} at {url}: {response.text[:200]}")
            return None

    def _call_openai_compatible(self, provider, prompt, temperature, max_tokens):
        headers = {"Authorization": "Bearer " + provider["key"], "Content-Type": "application/json"}
        if provider["name"] == "OpenRouter":
            headers["HTTP-Referer"] = "https://github.com/newsbot"
        payload = {
            "model": provider["model"],
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens
        }
        response = requests.post(provider["url"], headers=headers, json=payload, timeout=AI_TIMEOUT_SECONDS)
        if response.status_code == 200:
            return response.json()["choices"][0]["message"]["content"].strip()
        elif response.status_code == 429:
            return "RATE_LIMITED"
        elif response.status_code in [401, 403]:
            logger.error(f"  {provider['name']} auth error {response.status_code}: {response.text}")
            return "AUTH_ERROR"
        elif response.status_code == 404:
            logger.error(f"  {provider['name']} error 404 for model '{provider['model']}': {response.text[:200]}")
            if self._try_next_model(provider):
                return self._call_openai_compatible(provider, prompt, temperature, max_tokens)
            return "AUTH_ERROR"
        else:
            logger.error(f"  {provider['name']} error {response.status_code}: {response.text[:200]}")
            return None

    def _cache_key(self, provider: Dict[str, Any], prompt: str, temperature: float, max_tokens: int) -> str:
        provider_identity = f'{provider.get("name","")}|{provider.get("type","")}|{provider.get("url","")}'
        prompt_hash = hashlib.sha256(prompt.encode("utf-8", errors="ignore")).hexdigest()
        raw = f'{provider_identity}|{prompt_hash}|{temperature}|{max_tokens}'
        return hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()

    def query(self, prompt, temperature=0.2, max_tokens=500, images_b64=None):
        # We allow enough attempts so that it can try providers multiple times if rate limited.
        max_attempts = len(self.providers) * 4
        attempts = 0

        while attempts < max_attempts:
            if not self.providers:
                logger.error("  All AI providers failed or were removed!")
                return None

            provider = self._get_provider()
            attempts += 1
            self._smart_delay()

            try:
                if provider["type"] == "gemini":
                    result = self._call_gemini(provider, prompt, temperature, max_tokens, images_b64=images_b64)
                else:
                    result = self._call_openai_compatible(provider, prompt, temperature, max_tokens)

                if result == "AUTH_ERROR":
                    logger.error(
                        f"  Removing {provider['name']} from providers permanently due to authentication failure"
                    )
                    self.providers.remove(provider)
                    if self.providers:
                        self.current_provider_index = self.current_provider_index % len(self.providers)
                    continue

                elif result == "RATE_LIMITED":
                    provider["fails"] += 1
                    if len(self.providers) > 1:
                        # Reset fails count before switching so we don't get stuck later
                        provider["fails"] = 0
                        self._switch_provider()
                    else:
                        time.sleep(30)
                    continue

                elif result is not None:
                    # Success
                    provider["fails"] = 0
                    return result
                else:
                    provider["fails"] += 1
                    if provider["fails"] >= 3 and len(self.providers) > 1:
                        provider["fails"] = 0
                        self._switch_provider()
                    else:
                        time.sleep(5)

            except requests.exceptions.Timeout:
                logger.warning(f"  {provider['name']} timed out after {AI_TIMEOUT_SECONDS}s")
                if len(self.providers) > 1:
                    provider["fails"] = 0
                    self._switch_provider()
                else:
                    time.sleep(10)
            except Exception as e:
                logger.error(f"  Unexpected AI Engine Error: {str(e)}")
                time.sleep(5)

        return None

    def query_cached(self, prompt: str, temperature: float = 0.2, max_tokens: int = 500) -> Optional[str]:
        """
        Cache layer to reduce duplicate AI calls within the same process.
        Key is based on currently selected provider identity + prompt hash + params.
        """
        if not self.providers:
            return self.query(prompt, temperature=temperature, max_tokens=max_tokens)

        provider = self._get_provider()
        key = self._cache_key(provider, prompt, temperature, max_tokens)

        if key in self._cache:
            return self._cache[key]

        result = self.query(prompt, temperature=temperature, max_tokens=max_tokens)
        # Cache even failures (None) to avoid repeated storms for the same input/prompt.
        self._cache[key] = result
        return result

    def query_with_images(self, prompt: str, images_b64: list, temperature: float = 0.2, max_tokens: int = 3600):
        """Query Gemini Vision with base64-encoded JPEG page images."""
        gemini_providers = [p for p in self.providers if p.get("type") == "gemini"]
        if not gemini_providers:
            logger.info("No Gemini Vision provider available; skipping image-based extraction.")
            return None
        return self.query(prompt, temperature=temperature, max_tokens=max_tokens, images_b64=images_b64)

    def extract_json(self, text):
        if text is None:
            return None
        try:
            return json.loads(text)
        except Exception:
            pass
        try:
            start = text.find("{")
            end = text.rfind("}") + 1
            if start != -1 and end > start:
                return json.loads(text[start:end])
        except Exception:
            pass
        try:
            start = text.find("[")
            end = text.rfind("]") + 1
            if start != -1 and end > start:
                return json.loads(text[start:end])
        except Exception:
            pass
        return None


def get_ai_engine():
    """Lazy initialization of AI engine"""
    global _ai_instance
    if _ai_instance is None:
        _ai_instance = AIEngine()
    return _ai_instance


# Lazy-loaded singleton instance
_ai_instance = None

# Backwards compatibility - ai = get_ai_engine()
# Removed auto-initialization at import time to prevent failures when no API keys are configured
