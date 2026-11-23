"""Trusted configuration and redacted public access for hosted models."""

from collections.abc import Iterable
from dataclasses import dataclass


class ModelNotAvailable(LookupError):
    """The model is unknown or the caller lacks access to it."""


@dataclass(frozen=True)
class HostedModel:
    """Private server configuration for one hosted model."""

    model_id: str
    display_name: str
    provider: str

    def __post_init__(self) -> None:
        if not all(
            value.strip() for value in (self.model_id, self.display_name, self.provider)
        ):
            raise ValueError("model ID, display name, and provider are required")


@dataclass(frozen=True)
class PublicHostedModel:
    """Safe model descriptor intended for account-facing responses."""

    model_id: str
    display_name: str


class HostedModelCatalog:
    """Resolve only trusted, configured models against server-derived access."""

    def __init__(self, models: Iterable[HostedModel]) -> None:
        by_id: dict[str, HostedModel] = {}
        for model in models:
            if model.model_id in by_id:
                raise ValueError(f"duplicate hosted model ID: {model.model_id}")
            by_id[model.model_id] = model
        self._models = by_id

    def list_public(self, *, has_entitlement: bool) -> tuple[PublicHostedModel, ...]:
        """List descriptors visible under a permission decision made by the caller."""
        return tuple(
            PublicHostedModel(model.model_id, model.display_name)
            for model in self._models.values()
            if has_entitlement
        )

    def resolve(self, model_id: str, *, has_entitlement: bool) -> HostedModel:
        """Resolve an ID; unknown and unauthorized IDs share one safe failure."""
        model = self._models.get(model_id)
        if model is None or not has_entitlement:
            raise ModelNotAvailable("hosted model is not available")
        return model
