import pytest

from jobfit import budget


def test_records_and_refuses_past_limit(monkeypatch):
    monkeypatch.setenv("JOBFIT_BUDGET_USD", "1.00")
    budget.record(0.90, "test")
    assert budget.spent() == pytest.approx(0.90)
    budget.guard(0.05)  # 0.95 <= 1.00: allowed
    with pytest.raises(budget.BudgetExceeded):
        budget.guard(0.20)  # 1.10 > 1.00: refused before any request is sent


def test_default_budget_leaves_buffer_under_five_dollars(monkeypatch):
    monkeypatch.delenv("JOBFIT_BUDGET_USD", raising=False)
    assert budget.budget() < 5.0


def test_extractor_blocked_when_budget_spent(monkeypatch):
    import jobfit.extractor as ex

    monkeypatch.setenv("JOBFIT_BUDGET_USD", "0.001")
    called = []
    monkeypatch.setattr(ex, "client", lambda: called.append(1))
    with pytest.raises(budget.BudgetExceeded):
        ex.extract("any posting")
    assert not called  # no request was made
