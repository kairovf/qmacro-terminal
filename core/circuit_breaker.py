# core/circuit_breaker.py - Circuit Breaker Pattern para APIs Externas
# ============================================================================
# QMACRO Terminal v8.0 - Escala Institucional
# ============================================================================

from __future__ import annotations

import threading
import time
import logging
from enum import Enum
from typing import Any, Callable, Dict, Optional, TypeVar, Generic
from functools import wraps

logger = logging.getLogger("qmacro.circuit_breaker")

T = TypeVar("T")


# ============================================================================
# Circuit Breaker States
# ============================================================================

class CircuitState(Enum):
    """Estados do circuit breaker."""
    CLOSED = "CLOSED"      # Normal operation
    OPEN = "OPEN"          # Failing, rejecting requests
    HALF_OPEN = "HALF_OPEN"  # Testing if service recovered


# ============================================================================
# Circuit Breaker
# ============================================================================

class CircuitBreaker:
    """
    Circuit Breaker para proteção contra falhas em cascata.
    
    Estados:
    - CLOSED: Operação normal, todas as chamadas passam
    - OPEN: Serviço considerado indisponível, chamadas rejeitadas imediatamente
    - HALF_OPEN: Testando recuperação, permite algumas chamadas de teste
    
    Transições:
    - CLOSED -> OPEN: Quando failure_count >= failure_threshold
    - OPEN -> HALF_OPEN: Após reset_timeout segundos
    - HALF_OPEN -> CLOSED: Se chamada de teste suceder
    - HALF_OPEN -> OPEN: Se chamada de teste falhar
    """
    
    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        reset_timeout_seconds: float = 300,
        half_open_max_calls: int = 3,
        excluded_exceptions: tuple = (),
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout_seconds
        self.half_open_max_calls = half_open_max_calls
        self.excluded_exceptions = excluded_exceptions
        
        self._lock = threading.RLock()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = 0.0
        self._half_open_calls = 0
        self._trip_count = 0
        
        # Callbacks
        self._on_state_change: Optional[Callable[[str, CircuitState, CircuitState], None]] = None
    
    @property
    def state(self) -> CircuitState:
        """Estado atual do circuit breaker."""
        with self._lock:
            self._check_state_timeout()
            return self._state
    
    @property
    def is_closed(self) -> bool:
        return self.state == CircuitState.CLOSED
    
    @property
    def is_open(self) -> bool:
        return self.state == CircuitState.OPEN
    
    @property
    def is_half_open(self) -> bool:
        return self.state == CircuitState.HALF_OPEN
    
    def _check_state_timeout(self) -> None:
        """Verifica se deve transicionar de OPEN para HALF_OPEN."""
        if self._state == CircuitState.OPEN:
            if time.time() - self._last_failure_time >= self.reset_timeout:
                self._transition_to(CircuitState.HALF_OPEN)
    
    def _transition_to(self, new_state: CircuitState) -> None:
        """Transiciona para novo estado."""
        if self._state == new_state:
            return
        
        old_state = self._state
        self._state = new_state
        
        if new_state == CircuitState.CLOSED:
            self._failure_count = 0
            self._half_open_calls = 0
        elif new_state == CircuitState.HALF_OPEN:
            self._half_open_calls = 0
        elif new_state == CircuitState.OPEN:
            self._trip_count += 1
        
        logger.info(f"CircuitBreaker[{self.name}]: {old_state.value} -> {new_state.value}")
        
        if self._on_state_change:
            try:
                self._on_state_change(self.name, old_state, new_state)
            except Exception:
                pass
    
    def record_success(self) -> None:
        """Registra sucesso de uma chamada."""
        with self._lock:
            self._success_count += 1
            
            if self._state == CircuitState.HALF_OPEN:
                # Sucesso em half-open -> fechar circuit
                self._transition_to(CircuitState.CLOSED)
            elif self._state == CircuitState.CLOSED:
                # Reset failure count on success
                self._failure_count = max(0, self._failure_count - 1)
    
    def record_failure(self, exception: Optional[Exception] = None) -> None:
        """Registra falha de uma chamada."""
        # Verificar se exceção deve ser ignorada
        if exception and isinstance(exception, self.excluded_exceptions):
            return
        
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.time()
            
            if self._state == CircuitState.HALF_OPEN:
                # Falha em half-open -> abrir novamente
                self._transition_to(CircuitState.OPEN)
            elif self._state == CircuitState.CLOSED:
                if self._failure_count >= self.failure_threshold:
                    self._transition_to(CircuitState.OPEN)
    
    def allow_request(self) -> bool:
        """Verifica se uma requisição deve ser permitida."""
        with self._lock:
            self._check_state_timeout()
            
            if self._state == CircuitState.CLOSED:
                return True
            elif self._state == CircuitState.OPEN:
                return False
            elif self._state == CircuitState.HALF_OPEN:
                if self._half_open_calls < self.half_open_max_calls:
                    self._half_open_calls += 1
                    return True
                return False
        
        return False
    
    def reset(self) -> None:
        """Reseta o circuit breaker para estado fechado."""
        with self._lock:
            self._transition_to(CircuitState.CLOSED)
            self._failure_count = 0
            self._half_open_calls = 0
    
    def on_state_change(self, callback: Callable[[str, CircuitState, CircuitState], None]) -> None:
        """Define callback para mudança de estado."""
        self._on_state_change = callback
    
    def stats(self) -> Dict[str, Any]:
        """Retorna estatísticas do circuit breaker."""
        with self._lock:
            return {
                "name": self.name,
                "state": self._state.value,
                "failure_count": self._failure_count,
                "success_count": self._success_count,
                "trip_count": self._trip_count,
                "last_failure_age_s": int(time.time() - self._last_failure_time) if self._last_failure_time else -1,
            }
    
    def __call__(self, func: Callable[..., T]) -> Callable[..., T]:
        """Decorator para proteger função com circuit breaker."""
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            if not self.allow_request():
                raise CircuitOpenError(f"Circuit breaker '{self.name}' está aberto")
            
            try:
                result = func(*args, **kwargs)
                self.record_success()
                return result
            except Exception as e:
                self.record_failure(e)
                raise
        
        return wrapper


# ============================================================================
# Circuit Open Error
# ============================================================================

class CircuitOpenError(Exception):
    """Exceção lançada quando o circuit breaker está aberto."""
    pass


# ============================================================================
# Circuit Breaker Registry
# ============================================================================

class CircuitBreakerRegistry:
    """Registro centralizado de circuit breakers."""
    
    def __init__(
        self,
        failure_threshold: int = 5,
        reset_timeout: float = 300,
        half_open_max_calls: int = 3,
    ):
        self._lock = threading.Lock()
        self._breakers: Dict[str, CircuitBreaker] = {}
        self._default_config = {
            "failure_threshold": failure_threshold,
            "reset_timeout_seconds": reset_timeout,
            "half_open_max_calls": half_open_max_calls,
        }
    
    def get_or_create(
        self,
        name: str,
        failure_threshold: Optional[int] = None,
        reset_timeout_seconds: Optional[float] = None,
        half_open_max_calls: Optional[int] = None,
    ) -> CircuitBreaker:
        """Obtém ou cria um circuit breaker."""
        return self.get(name, failure_threshold, reset_timeout_seconds, half_open_max_calls)
    
    def get(
        self,
        name: str,
        failure_threshold: Optional[int] = None,
        reset_timeout_seconds: Optional[float] = None,
        half_open_max_calls: Optional[int] = None,
    ) -> CircuitBreaker:
        """Obtém ou cria um circuit breaker."""
        with self._lock:
            if name not in self._breakers:
                self._breakers[name] = CircuitBreaker(
                    name=name,
                    failure_threshold=failure_threshold or self._default_config["failure_threshold"],
                    reset_timeout_seconds=reset_timeout_seconds or self._default_config["reset_timeout_seconds"],
                    half_open_max_calls=half_open_max_calls or self._default_config["half_open_max_calls"],
                )
            return self._breakers[name]
    
    def set_defaults(
        self,
        failure_threshold: int = 5,
        reset_timeout_seconds: float = 300,
        half_open_max_calls: int = 3,
    ) -> None:
        """Define configuração padrão para novos circuit breakers."""
        self._default_config = {
            "failure_threshold": failure_threshold,
            "reset_timeout_seconds": reset_timeout_seconds,
            "half_open_max_calls": half_open_max_calls,
        }
    
    def all_stats(self) -> Dict[str, Dict[str, Any]]:
        """Retorna estatísticas de todos os circuit breakers."""
        with self._lock:
            return {name: cb.stats() for name, cb in self._breakers.items()}
    
    def reset_all(self) -> None:
        """Reseta todos os circuit breakers."""
        with self._lock:
            for cb in self._breakers.values():
                cb.reset()


# ============================================================================
# Global Registry
# ============================================================================

_registry: Optional[CircuitBreakerRegistry] = None


def get_registry() -> CircuitBreakerRegistry:
    """Obtém registro global de circuit breakers."""
    global _registry
    if _registry is None:
        _registry = CircuitBreakerRegistry()
    return _registry


def get_breaker(name: str, **kwargs) -> CircuitBreaker:
    """Atalho para obter circuit breaker do registro global."""
    return get_registry().get(name, **kwargs)


# ============================================================================
# Decorators
# ============================================================================

def with_circuit_breaker(
    name: str,
    failure_threshold: int = 5,
    reset_timeout_seconds: float = 300,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """
    Decorator para proteger função com circuit breaker.
    
    Uso:
        @with_circuit_breaker("my_api")
        def call_api():
            ...
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        breaker = get_breaker(
            name,
            failure_threshold=failure_threshold,
            reset_timeout_seconds=reset_timeout_seconds,
        )
        return breaker(func)
    
    return decorator


# ============================================================================
# Retry with Circuit Breaker
# ============================================================================

def retry_with_breaker(
    name: str,
    max_retries: int = 3,
    backoff_base: float = 1.0,
    backoff_max: float = 30.0,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """
    Decorator que combina retry com circuit breaker.
    
    Uso:
        @retry_with_breaker("my_api", max_retries=3)
        def call_api():
            ...
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        breaker = get_breaker(name)
        
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            last_exception: Optional[Exception] = None
            
            for attempt in range(max_retries + 1):
                if not breaker.allow_request():
                    raise CircuitOpenError(f"Circuit breaker '{name}' está aberto")
                
                try:
                    result = func(*args, **kwargs)
                    breaker.record_success()
                    return result
                except CircuitOpenError:
                    raise
                except Exception as e:
                    last_exception = e
                    breaker.record_failure(e)
                    
                    if attempt < max_retries and breaker.allow_request():
                        delay = min(backoff_max, backoff_base * (2 ** attempt))
                        time.sleep(delay)
                    else:
                        break
            
            if last_exception:
                raise last_exception
            raise RuntimeError(f"Retry exausto para {name}")
        
        return wrapper
    
    return decorator
