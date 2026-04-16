# qmacro_analyzer.py (v1.6 - Circuit Breaker + Key Fallback + Anti-Spam)

import os
import json
import time
from openai import OpenAI

class SentimentAnalyzer:
    """
    Analyzer OpenAI-compatible (DeepSeek) com:
      - Fallback de chave via variável de ambiente (DEEPSEEK_API_KEY)
      - Circuit breaker (desativa após 401 para evitar spam e custo operacional)
      - Backoff simples para erros transitórios
    """

    def __init__(self, config: dict):
        self.config = config or {}
        self.enabled = bool(self.config.get("enable_sentiment_analysis", True))

        self._disabled_until = 0.0
        self._disabled_reason = ""
        self._last_log_ts = 0.0
        self._error_streak = 0

        if not self.enabled:
            print("[Analyzer] Desativado via config (enable_sentiment_analysis=false).")
            self.api_client = None
            return

        api_key = (self.config.get("deepseek_api_key") or os.getenv("DEEPSEEK_API_KEY") or "").strip()
        if not api_key:
            self._trip_circuit("API key ausente (deepseek_api_key / DEEPSEEK_API_KEY).", cooldown_seconds=24*3600)
            self.api_client = None
            return

        base_url = (self.config.get("deepseek_base_url") or "https://api.deepseek.com/v1").strip()
        try:
            self.api_client = OpenAI(api_key=api_key, base_url=base_url)
            print("[Analyzer] Inicializado (DeepSeek OpenAI-compatible).")
        except Exception as e:
            self.api_client = None
            self._trip_circuit(f"Falha ao inicializar cliente: {e}", cooldown_seconds=3600)

    def _now(self) -> float:
        return time.time()

    def _is_disabled(self) -> bool:
        return self._now() < self._disabled_until

    def _log_throttled(self, msg: str, min_interval_seconds: int = 20):
        ts = self._now()
        if ts - self._last_log_ts >= min_interval_seconds:
            print(msg)
            self._last_log_ts = ts

    def _trip_circuit(self, reason: str, cooldown_seconds: int = 1800):
        self._disabled_until = self._now() + max(60, int(cooldown_seconds))
        self._disabled_reason = str(reason)
        self._error_streak = 0
        self._log_throttled(f"[Analyzer] CIRCUIT OPEN: {self._disabled_reason} (cooldown={cooldown_seconds}s)")

    def _is_auth_error(self, e: Exception) -> bool:
        msg = str(e).lower()
        return ("error code: 401" in msg) or ("authentication" in msg) or ("api key" in msg and "invalid" in msg)

    def _is_rate_limit_or_transient(self, e: Exception) -> bool:
        msg = str(e).lower()
        return ("429" in msg) or ("rate" in msg and "limit" in msg) or ("timeout" in msg) or ("timed out" in msg) or ("connection" in msg)

    def _safe_call(self, fn):
        if not self.enabled or self.api_client is None:
            return None
        if self._is_disabled():
            self._log_throttled(f"[Analyzer] Desativado temporariamente: {self._disabled_reason}", min_interval_seconds=120)
            return None

        try:
            out = fn()
            self._error_streak = 0
            return out
        except Exception as e:
            if self._is_auth_error(e):
                self._trip_circuit(f"AUTH 401: chave inválida/expirada. Detalhe: {e}", cooldown_seconds=24*3600)
                return None

            if self._is_rate_limit_or_transient(e):
                self._error_streak += 1
                sleep_s = min(60, 2 ** min(self._error_streak, 5))
                self._log_throttled(f"[Analyzer] Erro transitório (streak={self._error_streak}). Backoff {sleep_s}s. Detalhe: {e}")
                time.sleep(sleep_s)
                return None

            self._log_throttled(f"[Analyzer] Erro inesperado: {e}")
            return None

    def is_policy_maker_statement(self, news_title: str) -> bool:
        if not self.enabled or not news_title:
            return False

        prompt = f"""A notícia a seguir é sobre uma declaração, decisão ou ação diretamente relacionada à política monetária
de um banco central ou de um membro do governo com poder sobre a economia?
Responda estritamente com 'Sim' ou 'Não'.

Notícia: \"{news_title}\""""

        def _call():
            return self.api_client.chat.completions.create(
                model=self.config.get("deepseek_model_relevance", "deepseek-chat"),
                messages=[{"role": "user", "content": prompt}],
                max_tokens=5,
                temperature=0.0,
                timeout=float(self.config.get("deepseek_timeout_seconds", 45.0))
            )

        resp = self._safe_call(_call)
        if resp is None:
            return False

        answer = (resp.choices[0].message.content or "").strip().lower()
        return "sim" in answer

    def get_analysis(self, news_title: str) -> str:
        if not self.enabled or not news_title:
            return json.dumps({"sentimento": "Neutro", "justificativa": "Analyzer desativado ou título vazio.", "tipo_fonte": "N/A"})

        prompt = f"""Sua tarefa é analisar o título de notícia de mercado financeiro abaixo e retornar um objeto JSON.

As classificações de sentimento possíveis são: "Hawkish", "Dovish", ou "Neutro".
- "Hawkish": política monetária restritiva (juros altos, aperto, etc.)
- "Dovish": política monetária expansionista (cortes, estímulo, etc.)
- "Neutro": factual sem viés direcional claro.

Classifique também o "tipo_fonte" em:
- "Citação Direta"
- "Análise de Mercado"
- "Manchete Geral"

Responda estritamente no formato JSON com as chaves:
"sentimento", "justificativa", "tipo_fonte"
Sem texto antes ou depois do JSON.

Título: \"{news_title}\""""

        def _call():
            return self.api_client.chat.completions.create(
                model=self.config.get("deepseek_model_analysis", "deepseek-chat"),
                messages=[
                    {"role": "system", "content": "Você retorna apenas JSON válido com as chaves 'sentimento', 'justificativa' e 'tipo_fonte'."},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=400,
                temperature=0.0,
                response_format={"type": "json_object"},
                timeout=float(self.config.get("deepseek_timeout_seconds", 45.0))
            )

        resp = self._safe_call(_call)
        if resp is None:
            if self._is_disabled() and "auth 401" in (self._disabled_reason or "").lower():
                return json.dumps({"sentimento": "Neutro", "justificativa": "Analyzer desativado: chave DeepSeek inválida/expirada (401).", "tipo_fonte": "N/A"})
            return json.dumps({"sentimento": "Neutro", "justificativa": "Falha temporária do Analyzer (timeout/rate-limit).", "tipo_fonte": "N/A"})

        return resp.choices[0].message.content
