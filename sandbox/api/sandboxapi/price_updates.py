"""Connect price refreshes to administrative audit events."""

from sqlmodel import Session

from .audit import record
from .configuration import Settings
from .errors import AdminError
from .pricing import PriceReport, PricingBusy, PricingError, refresh


def update_prices(
    config: Settings, session: Session, actor: str, ip: str, *, source: str | None = None, dry_run: bool = False
) -> PriceReport:
    """Refresh prices and record the outcome of every attempted update."""
    try:
        report = refresh(config.prices, config.prices_source if source is None else source, dry_run=dry_run)
    except PricingBusy as error:
        raise AdminError(409, str(error)) from error
    except PricingError as error:
        record(session, actor, "prices.updated", "Failed: 0 added, 0 changed, 0 kept", ip)
        session.commit()
        raise AdminError(502, str(error)) from error
    detail = f"{len(report.added)} added, {len(report.changed_models)} changed, {len(report.kept)} kept"
    if dry_run:
        detail = f"Dry run: {detail}"
    record(session, actor, "prices.updated", detail, ip)
    session.commit()
    return report
