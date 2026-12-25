"""统一多模型 AI Provider Manager。

核心职责：
1. 管理多个 AI 服务商与不同 API 协议适配器（OpenAI / Anthropic / Gemini / OpenAI兼容 / 自定义）。
2. 按创作任务类型路由模型（热点分析 / 爆款拆解 / 微头条写作 / 深度写作 / 质量检查 -> 默认主模型）。
3. 支持失败自动重试（指数退避）及主模型 -> 备用模型（Fallback）自动切换。
4. 强制执行连接测试准入：只有 is_verified=1 的可用模型才能参与调度。
5. 统一记录每次调用日志、Token 用量与有可靠价格数据时的精确费用，严格脱敏 API Key。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from finance_workbench.logging_utils import get_logger, redact_secrets
from finance_workbench.models import ai_logs, ai_provider_repo
from finance_workbench.services import secret_store
from finance_workbench.services.ai_adapters import (
    AdapterChatRequest,
    AdapterChatResponse,
    AdapterError,
    build_adapter,
)

logger = get_logger(__name__)


class AIProviderManagerError(Exception):
    """AI Provider Manager 统一业务异常（面向用户的中文脱敏说明）。"""


@dataclass
class ModelTestResult:
    ok: bool
    model_id: int
    provider_name: str
    protocol: str
    base_url: str
    model_name: str
    latency_ms: int
    message: str
    sample: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class ManagedCallResult:
    text: str
    provider_id: int
    model_id: int
    provider_name: str
    protocol: str
    base_url: str
    model_name: str
    task_type: str
    latency_ms: int
    retry_count: int
    is_fallback_used: bool
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    tokens_estimated: bool
    estimated_cost: float | None
    currency: str


class AIProviderManager:
    """多服务商 AI 调用与生命周期管理器。"""

    def __init__(self, *, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep_fn

    # ---------- 路由解析 ----------

    def resolve_models_for_task(self, purpose_or_task: str = "general") -> tuple[dict | None, dict | None, str]:
        """返回 (主选已验证模型, 备用已验证模型, 归一任务类型)。"""
        task_type = ai_provider_repo.resolve_task_type(purpose_or_task)
        routes = ai_provider_repo.get_task_routes()
        routed_model = routes.get(task_type) if task_type in ai_provider_repo.TASK_TYPES else None
        parent = ai_provider_repo.TASK_ROUTE_PARENT.get(task_type)
        if routed_model is None and parent:
            routed_model = routes.get(parent)
        default_model = ai_provider_repo.get_default_model()
        primary = routed_model or default_model

        fallback = ai_provider_repo.get_fallback_model()
        if primary and fallback and int(fallback["id"]) == int(primary["id"]):
            fallback = None
        # 若任务路由模型失败且默认主模型不同于该路由模型，也可把默认主模型作为优先回退候选
        if primary and fallback is None and default_model and int(default_model["id"]) != int(primary["id"]):
            fallback = default_model

        return primary, fallback, task_type

    def has_active_model(self, purpose_or_task: str = "general") -> bool:
        primary, _, _ = self.resolve_models_for_task(purpose_or_task)
        return primary is not None

    # ---------- 底层单模型执行（含重试） ----------

    def _invoke_single_model(
        self,
        model_record: dict,
        *,
        prompt: str,
        system: str | None,
        max_tokens: int,
        override_retries: int | None = None,
    ) -> tuple[AdapterChatResponse, int, int]:
        """调用指定模型并按服务商配置自动重试可恢复错误。返回 (response, latency_ms, retries_used)。"""
        provider = ai_provider_repo.get_provider(int(model_record["provider_id"]))
        if provider is None:
            raise AdapterError("所属服务商不存在。")
        if not provider["enabled"]:
            raise AdapterError(f"服务商「{provider['name']}」已停用。")

        api_key, _source = secret_store.resolve_provider_secret(
            provider["secret_ref"],
            env_key_name=provider.get("env_key_name", ""),
        )
        if not api_key:
            raise AdapterError(f"服务商「{provider['name']}」尚未配置 API Key。")

        adapter = build_adapter(
            provider["protocol"],
            base_url=provider["base_url"],
            api_key=api_key,
            extra_headers=provider.get("extra_headers") or {},
            custom_config=provider.get("custom_config") or {},
            timeout=float(provider.get("timeout_seconds") or 60.0),
        )
        effective_max_tokens = min(int(max_tokens), int(model_record.get("max_output_tokens") or max_tokens))
        request = AdapterChatRequest(
            model=model_record["model_name"],
            prompt=prompt,
            system=system,
            max_tokens=max(16, effective_max_tokens),
            timeout=float(provider.get("timeout_seconds") or 60.0),
        )

        max_retries = int(provider.get("max_retries") or 0) if override_retries is None else max(0, int(override_retries))
        started = time.perf_counter()
        attempt = 0
        last_exc: AdapterError | None = None

        while attempt <= max_retries:
            try:
                resp = adapter.complete(request)
                latency_ms = int((time.perf_counter() - started) * 1000)
                return resp, latency_ms, attempt
            except AdapterError as exc:
                last_exc = exc
                if not exc.retriable or attempt >= max_retries:
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    exc.latency_ms = latency_ms  # type: ignore[attr-defined]
                    exc.retries_used = attempt  # type: ignore[attr-defined]
                    raise
                backoff = min(4.0, 0.5 * (2**attempt))
                logger.warning(
                    "Retriable AI error on provider=%s model=%s attempt=%d/%d: %s",
                    provider["name"],
                    model_record["model_name"],
                    attempt + 1,
                    max_retries,
                    redact_secrets(exc.message, [api_key]),
                )
                self._sleep(backoff)
                attempt += 1
            except Exception as exc:  # noqa: BLE001
                latency_ms = int((time.perf_counter() - started) * 1000)
                safe_msg = redact_secrets(str(exc), [api_key])[:260]
                wrapped = AdapterError(f"调用异常：{safe_msg}", retriable=False)
                wrapped.latency_ms = latency_ms  # type: ignore[attr-defined]
                wrapped.retries_used = attempt  # type: ignore[attr-defined]
                raise wrapped from exc

        raise last_exc or AdapterError("未知调用失败")

    # ---------- 连接测试（准入网关） ----------

    def test_model_connection(self, model_id: int) -> ModelTestResult:
        """执行真实最小化连接测试，并更新模型的可用验证状态（is_verified）。"""
        model_rec = ai_provider_repo.get_model(model_id)
        if model_rec is None:
            raise AIProviderManagerError(f"模型不存在：#{model_id}")
        provider = ai_provider_repo.get_provider(int(model_rec["provider_id"]))
        if provider is None:
            raise AIProviderManagerError("所属服务商不存在。")

        probe_prompt = "请只回复两个字母：OK"
        try:
            resp, latency_ms, _ = self._invoke_single_model(
                model_rec,
                prompt=probe_prompt,
                system=None,
                max_tokens=16,
                override_retries=0,
            )
        except AdapterError as exc:
            latency_ms = int(getattr(exc, "latency_ms", 0) or 0)
            safe_err = redact_secrets(exc.message)
            ai_provider_repo.record_model_test_result(
                model_id,
                ok=False,
                message=safe_err,
                latency_ms=latency_ms,
            )
            ai_provider_repo.log_usage(
                provider_id=provider["id"],
                model_id=model_rec["id"],
                provider_name=provider["name"],
                protocol=provider["protocol"],
                model_name=model_rec["model_name"],
                task_type="connection_test",
                prompt_name="connection_probe",
                ok=False,
                latency_ms=latency_ms,
                prompt_chars=len(probe_prompt),
                error_message=safe_err,
            )
            return ModelTestResult(
                ok=False,
                model_id=model_rec["id"],
                provider_name=provider["name"],
                protocol=provider["protocol"],
                base_url=provider["base_url"],
                model_name=model_rec["model_name"],
                latency_ms=latency_ms,
                message=safe_err,
            )

        msg = "连接测试通过，模型已标记为可用。"
        ai_provider_repo.record_model_test_result(
            model_id,
            ok=True,
            message=msg,
            latency_ms=latency_ms,
        )
        cost = ai_provider_repo.compute_reliable_cost(
            resp.usage.prompt_tokens,
            resp.usage.completion_tokens,
            model_rec.get("input_price_per_1m"),
            model_rec.get("output_price_per_1m"),
        )
        ai_provider_repo.log_usage(
            provider_id=provider["id"],
            model_id=model_rec["id"],
            provider_name=provider["name"],
            protocol=provider["protocol"],
            model_name=model_rec["model_name"],
            task_type="connection_test",
            prompt_name="connection_probe",
            ok=True,
            latency_ms=latency_ms,
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
            total_tokens=resp.usage.total_tokens,
            tokens_estimated=resp.usage.is_estimated,
            estimated_cost=cost,
            currency=model_rec.get("currency", "USD"),
            prompt_chars=len(probe_prompt),
            response_chars=len(resp.text),
            response_excerpt=resp.text[:200],
        )
        # 若系统中尚无任何默认主模型，首个通过连接测试的模型自动设为默认主模型，减少配置摩擦
        if ai_provider_repo.get_default_model() is None and provider.get("enabled") and model_rec.get("enabled"):
            try:
                ai_provider_repo.set_default_model(model_id)
            except ValueError:
                pass

        return ModelTestResult(
            ok=True,
            model_id=model_rec["id"],
            provider_name=provider["name"],
            protocol=provider["protocol"],
            base_url=provider["base_url"],
            model_name=model_rec["model_name"],
            latency_ms=latency_ms,
            message=msg,
            sample=resp.text[:120],
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
        )

    def fetch_provider_models(self, provider_id: int) -> list[str]:
        """拉取指定服务商支持的远端模型 ID 列表。"""
        provider = ai_provider_repo.get_provider(provider_id)
        if provider is None:
            raise AIProviderManagerError(f"服务商不存在：#{provider_id}")
        api_key, _ = secret_store.resolve_provider_secret(
            provider["secret_ref"],
            env_key_name=provider.get("env_key_name", ""),
        )
        if not api_key:
            raise AIProviderManagerError(f"服务商「{provider['name']}」尚未配置 API Key。")
        adapter = build_adapter(
            provider["protocol"],
            base_url=provider["base_url"],
            api_key=api_key,
            extra_headers=provider.get("extra_headers") or {},
            custom_config=provider.get("custom_config") or {},
            timeout=float(provider.get("timeout_seconds") or 30.0),
        )
        try:
            return adapter.list_models()
        except AdapterError as exc:
            raise AIProviderManagerError(redact_secrets(exc.message)) from exc

    # ---------- 正式业务调用（含重试 + 备用模型自动切换 + 审计） ----------

    def complete_with_meta(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
        purpose: str = "general",
        prompt_name: str = "",
    ) -> ManagedCallResult:
        primary, fallback, task_type = self.resolve_models_for_task(purpose)
        if primary is None:
            raise AIProviderManagerError(
                "当前没有已通过连接测试的可用 AI 模型。请前往「AI 模型管理」添加模型并完成连接测试。"
            )

        try:
            resp, latency_ms, retries = self._invoke_single_model(
                primary,
                prompt=prompt,
                system=system,
                max_tokens=max_tokens,
            )
            return self._record_success(
                model_rec=primary,
                resp=resp,
                task_type=purpose or task_type,
                prompt_name=prompt_name,
                prompt=prompt,
                latency_ms=latency_ms,
                retry_count=retries,
                is_fallback_used=False,
            )
        except AdapterError as primary_exc:
            p_latency = int(getattr(primary_exc, "latency_ms", 0) or 0)
            p_retries = int(getattr(primary_exc, "retries_used", 0) or 0)
            self._record_failure(
                model_rec=primary,
                task_type=purpose or task_type,
                prompt_name=prompt_name,
                prompt=prompt,
                latency_ms=p_latency,
                retry_count=p_retries,
                is_fallback_used=False,
                error_msg=primary_exc.message,
            )
            if fallback is None:
                raise AIProviderManagerError(redact_secrets(primary_exc.message)) from primary_exc

            logger.warning(
                "Primary model %s failed (%s), switching to fallback model %s",
                primary["model_name"],
                redact_secrets(primary_exc.message),
                fallback["model_name"],
            )
            try:
                fb_resp, fb_latency, fb_retries = self._invoke_single_model(
                    fallback,
                    prompt=prompt,
                    system=system,
                    max_tokens=max_tokens,
                )
                return self._record_success(
                    model_rec=fallback,
                    resp=fb_resp,
                    task_type=purpose or task_type,
                    prompt_name=prompt_name,
                    prompt=prompt,
                    latency_ms=fb_latency,
                    retry_count=fb_retries,
                    is_fallback_used=True,
                )
            except AdapterError as fb_exc:
                fb_lat = int(getattr(fb_exc, "latency_ms", 0) or 0)
                fb_ret = int(getattr(fb_exc, "retries_used", 0) or 0)
                self._record_failure(
                    model_rec=fallback,
                    task_type=purpose or task_type,
                    prompt_name=prompt_name,
                    prompt=prompt,
                    latency_ms=fb_lat,
                    retry_count=fb_ret,
                    is_fallback_used=True,
                    error_msg=fb_exc.message,
                )
                combined = (
                    f"主模型（{primary['model_name']}）失败：{redact_secrets(primary_exc.message)}；"
                    f"备用模型（{fallback['model_name']}）亦失败：{redact_secrets(fb_exc.message)}"
                )
                raise AIProviderManagerError(combined) from fb_exc

    def complete_with_model(
        self,
        model_rec: dict,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int = 1024,
        purpose: str = "general",
        prompt_name: str = "",
    ) -> ManagedCallResult:
        """只调用指定模型（不走主备切换），成功失败都照常记账。"""
        try:
            resp, latency_ms, retries = self._invoke_single_model(
                model_rec, prompt=prompt, system=system, max_tokens=max_tokens
            )
        except AdapterError as exc:
            self._record_failure(
                model_rec=model_rec,
                task_type=purpose,
                prompt_name=prompt_name,
                prompt=prompt,
                latency_ms=int(getattr(exc, "latency_ms", 0) or 0),
                retry_count=int(getattr(exc, "retries_used", 0) or 0),
                is_fallback_used=False,
                error_msg=exc.message,
            )
            raise AIProviderManagerError(redact_secrets(exc.message)) from exc
        return self._record_success(
            model_rec=model_rec,
            resp=resp,
            task_type=purpose,
            prompt_name=prompt_name,
            prompt=prompt,
            latency_ms=latency_ms,
            retry_count=retries,
            is_fallback_used=False,
        )

    def _record_success(
        self,
        *,
        model_rec: dict,
        resp: AdapterChatResponse,
        task_type: str,
        prompt_name: str,
        prompt: str,
        latency_ms: int,
        retry_count: int,
        is_fallback_used: bool,
    ) -> ManagedCallResult:
        cost = ai_provider_repo.compute_reliable_cost(
            resp.usage.prompt_tokens,
            resp.usage.completion_tokens,
            model_rec.get("input_price_per_1m"),
            model_rec.get("output_price_per_1m"),
        )
        currency = str(model_rec.get("currency") or "USD")
        ai_provider_repo.log_usage(
            provider_id=int(model_rec["provider_id"]),
            model_id=int(model_rec["id"]),
            provider_name=str(model_rec.get("provider_name") or ""),
            protocol=str(model_rec.get("protocol") or ""),
            model_name=str(model_rec["model_name"]),
            task_type=task_type,
            prompt_name=prompt_name,
            ok=True,
            is_fallback_used=is_fallback_used,
            retry_count=retry_count,
            latency_ms=latency_ms,
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
            total_tokens=resp.usage.total_tokens,
            tokens_estimated=resp.usage.is_estimated,
            estimated_cost=cost,
            currency=currency,
            prompt_chars=len(prompt),
            response_chars=len(resp.text),
            response_excerpt=resp.text[:1000],
        )
        return ManagedCallResult(
            text=resp.text,
            provider_id=int(model_rec["provider_id"]),
            model_id=int(model_rec["id"]),
            provider_name=str(model_rec.get("provider_name") or ""),
            protocol=str(model_rec.get("protocol") or ""),
            base_url=str(model_rec.get("base_url") or ""),
            model_name=str(model_rec["model_name"]),
            task_type=task_type,
            latency_ms=latency_ms,
            retry_count=retry_count,
            is_fallback_used=is_fallback_used,
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
            total_tokens=resp.usage.total_tokens,
            tokens_estimated=resp.usage.is_estimated,
            estimated_cost=cost,
            currency=currency,
        )

    def _record_failure(
        self,
        *,
        model_rec: dict,
        task_type: str,
        prompt_name: str,
        prompt: str,
        latency_ms: int,
        retry_count: int,
        is_fallback_used: bool,
        error_msg: str,
    ) -> None:
        safe_err = redact_secrets(error_msg)
        ai_provider_repo.log_usage(
            provider_id=int(model_rec["provider_id"]),
            model_id=int(model_rec["id"]),
            provider_name=str(model_rec.get("provider_name") or ""),
            protocol=str(model_rec.get("protocol") or ""),
            model_name=str(model_rec["model_name"]),
            task_type=task_type,
            prompt_name=prompt_name,
            ok=False,
            is_fallback_used=is_fallback_used,
            retry_count=retry_count,
            latency_ms=latency_ms,
            prompt_chars=len(prompt),
            error_message=safe_err,
        )

    def get_client(self, purpose: str = "general", prompt_name: str = "") -> "ManagedAIClient":
        """返回兼容原有 AIService 协议的受管客户端对象。"""
        primary, _, _ = self.resolve_models_for_task(purpose)
        if primary is None:
            raise AIProviderManagerError("尚未配置已通过连接测试的可用模型。")
        return ManagedAIClient(manager=self, primary_model=primary, purpose=purpose, prompt_name=prompt_name)


class ManagedAIClient:
    """实现 AIService.complete 协议的受管客户端，无缝兼容全项目既有业务调用。"""

    def __init__(
        self,
        *,
        manager: AIProviderManager,
        primary_model: dict,
        purpose: str = "general",
        prompt_name: str = "",
    ) -> None:
        self._manager = manager
        self.model = str(primary_model["model_name"])
        self.base_url = str(primary_model.get("base_url") or "")
        self.provider_name = str(primary_model.get("provider_name") or "")
        self.protocol = str(primary_model.get("protocol") or "")
        self.purpose = purpose
        self.prompt_name = prompt_name
        self.last_result: ManagedCallResult | None = None
        # 标记已由 AIProviderManager 写入 ai_usage_logs，供 ai_json 同步状态
        self.is_managed = True

    def complete(self, prompt: str, *, system: str | None = None, max_tokens: int = 1024) -> str:
        result = self._manager.complete_with_meta(
            prompt,
            system=system,
            max_tokens=max_tokens,
            purpose=self.purpose,
            prompt_name=self.prompt_name,
        )
        self.last_result = result
        # 若发生了备用模型切换，同步更新实际使用的 model 与 base_url
        self.model = result.model_name
        self.base_url = result.base_url
        self.provider_name = result.provider_name
        # 同时在旧表 ai_call_logs 保留一条兼容记录，保证旧统计不缺失
        try:
            ai_logs.log_ai_call(
                purpose=self.purpose,
                prompt_name=self.prompt_name,
                model=result.model_name,
                base_url=result.base_url,
                ok=True,
                latency_ms=result.latency_ms,
                prompt_chars=len(prompt),
                response_chars=len(result.text),
                response_excerpt=result.text[:1000],
            )
        except Exception:  # noqa: BLE001
            pass
        return result.text
