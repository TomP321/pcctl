"""Read and refresh the model prices used for cost estimates."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from ...context import client_ip, context
from ...errors import AdminError
from ...models.user import User
from ...price_updates import update_prices
from ...pricing import FIELDS, PricingError, read_table, updated_date
from ...security.sessions import require_admin


def router() -> APIRouter:
    """Build the model prices router."""
    routes = APIRouter(prefix="/prices")

    @routes.get("")
    def list_prices(request: Request) -> dict[str, Any]:
        """List rates in ascending model order with null for missing fields."""
        config = context(request).settings
        try:
            table = read_table(config.prices)
        except PricingError as error:
            raise AdminError(502, str(error)) from error
        return {
            "updated": updated_date(table),
            "source": config.prices_source,
            "models": [
                {"model": name, **{field: table[name].get(field) for field, original in FIELDS}}
                for name in sorted(table)
                if name != "_about"
            ],
        }

    @routes.post("")
    def refresh_prices(request: Request, user: Annotated[User, Depends(require_admin)]) -> dict[str, Any]:
        """Run the refresh in FastAPI's worker thread."""
        state = context(request)
        with state.db.session() as session:
            report = update_prices(state.settings, session, user.username, client_ip(request))
        return {
            "changed": report.changed,
            "updated": report.updated,
            "added": [model.model for model in report.added],
            "changed_models": report.changed_models,
            "kept": report.kept,
        }

    return routes
