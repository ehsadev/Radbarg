import pytest

from hosted_models import HostedModel, HostedModelCatalog, ModelNotAvailable


@pytest.fixture
def catalog() -> HostedModelCatalog:
    return HostedModelCatalog(
        (
            HostedModel("chat-basic", "Basic chat", "provider-internal"),
            HostedModel("chat-open", "Open chat", "internal-provider"),
        )
    )


def test_public_catalog_redacts_provider_and_filters_by_server_permission(
    catalog: HostedModelCatalog,
) -> None:
    public = catalog.list_public(has_entitlement=False)

    assert public == ()

    entitled = catalog.list_public(has_entitlement=True)
    assert [model.model_id for model in entitled] == ["chat-basic", "chat-open"]
    assert all(not hasattr(model, "provider") for model in entitled)


def test_resolve_rejects_unknown_and_ineligible_models_identically(
    catalog: HostedModelCatalog,
) -> None:
    with pytest.raises(ModelNotAvailable, match="not available"):
        catalog.resolve("chat-basic", has_entitlement=False)
    with pytest.raises(ModelNotAvailable, match="not available"):
        catalog.resolve("unconfigured", has_entitlement=True)
    with pytest.raises(ModelNotAvailable, match="not available"):
        catalog.resolve("chat-open", has_entitlement=False)


def test_resolve_returns_trusted_configuration_when_eligible(
    catalog: HostedModelCatalog,
) -> None:
    assert (
        catalog.resolve("chat-basic", has_entitlement=True).provider
        == "provider-internal"
    )
    assert catalog.resolve("chat-open", has_entitlement=True).model_id == "chat-open"


def test_catalog_rejects_duplicate_ids_and_invalid_configuration() -> None:
    model = HostedModel("same", "Name", "provider")
    with pytest.raises(ValueError, match="duplicate"):
        HostedModelCatalog((model, model))
    with pytest.raises(ValueError, match="required"):
        HostedModel(" ", "Name", "provider")
