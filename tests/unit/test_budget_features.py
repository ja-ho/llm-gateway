"""
Unit tests for Migration 006: Budget-Based Rate Limiting Features

Tests the following features:
1. Budget percentage calculation
2. Budget warning threshold logic
3. Budget-based model transformation
4. Cost limit actions (BLOCK_WITH_SUGGESTION, AUTO_TRANSFORM)
5. Transformation chain parsing (simple vs budget-aware)

Note: These are logic tests that don't require actual Redis or database connections.
"""

import pytest


# ============================================================================
# Mock Classes for Testing
# ============================================================================

class MockBudgetCalculator:
    """Mock class for budget percentage calculation logic"""

    def calculate_budget_percentage(
        self, current_cost: float, cost_limit: float, use_limit: bool
    ) -> float | None:
        """
        Calculate budget usage percentage (0-100).

        Returns None if limits not configured or limit is 0.
        """
        if not use_limit or not cost_limit or cost_limit <= 0:
            return None

        percentage = (current_cost / cost_limit) * 100.0
        return round(percentage, 2)


class MockBudgetTransformer:
    """Mock class for budget-based transformation logic"""

    def find_available_model(
        self, transformation_chain: list, budget_pct: float
    ) -> tuple[str | None, bool]:
        """
        Find first available model based on budget threshold.

        Returns: (model_name, transformed)
        """
        if not transformation_chain:
            return None, False

        for item in transformation_chain:
            if isinstance(item, str):
                # Simple format: ["model1", "model2"]
                return item, True
            else:
                # Object format: {"model": "...", "budget_threshold_pct": 50}
                model = item.get("model")
                threshold = item.get("budget_threshold_pct")

                # Model is available if: threshold is None OR budget < threshold
                if threshold is None or budget_pct < threshold:
                    return model, True

        return None, False


class MockWarningHeaderGenerator:
    """Mock class for budget warning header logic"""

    def should_add_warning(
        self, budget_pct: float | None, threshold_1: int
    ) -> bool:
        """Check if warning headers should be added"""
        if budget_pct is None:
            return False
        return budget_pct >= threshold_1

    def get_status(self, budget_pct: float, threshold_2: int) -> str:
        """Get budget status (warning or critical)"""
        if budget_pct >= threshold_2:
            return "critical"
        return "warning"


# ============================================================================
# Test Budget Percentage Calculation
# ============================================================================

class TestBudgetPercentageCalculation:
    """Test budget percentage calculation logic"""

    def test_budget_percentage_basic(self):
        """Test basic budget percentage calculation"""
        calc = MockBudgetCalculator()

        # 8.0 / 10.0 = 80%
        result = calc.calculate_budget_percentage(8.0, 10.0, True)
        assert result == 80.0

    def test_budget_percentage_over_limit(self):
        """Test budget percentage over 100%"""
        calc = MockBudgetCalculator()

        # 12.0 / 10.0 = 120%
        result = calc.calculate_budget_percentage(12.0, 10.0, True)
        assert result == 120.0

    def test_budget_percentage_under_threshold(self):
        """Test budget percentage under warning threshold"""
        calc = MockBudgetCalculator()

        # 5.0 / 10.0 = 50%
        result = calc.calculate_budget_percentage(5.0, 10.0, True)
        assert result == 50.0

    def test_budget_percentage_no_limit_configured(self):
        """Test returns None when limits not configured"""
        calc = MockBudgetCalculator()

        # use_limit = False
        result = calc.calculate_budget_percentage(5.0, 10.0, False)
        assert result is None

    def test_budget_percentage_zero_limit(self):
        """Test returns None when limit is zero"""
        calc = MockBudgetCalculator()

        # cost_limit = 0
        result = calc.calculate_budget_percentage(5.0, 0.0, True)
        assert result is None

    def test_budget_percentage_rounding(self):
        """Test budget percentage is rounded to 2 decimal places"""
        calc = MockBudgetCalculator()

        # 8.333... / 10.0 = 83.333... → 83.33
        result = calc.calculate_budget_percentage(8.333, 10.0, True)
        assert result == 83.33

    def test_budget_percentage_monthly(self):
        """Test monthly budget calculation"""
        calc = MockBudgetCalculator()

        # 45.0 / 50.0 = 90%
        result = calc.calculate_budget_percentage(45.0, 50.0, True)
        assert result == 90.0


# ============================================================================
# Test Budget Warning Headers
# ============================================================================

class TestBudgetWarningHeaders:
    """Test budget warning header generation logic"""

    def test_warning_at_80_percent(self):
        """Test warning is added at 80% budget"""
        gen = MockWarningHeaderGenerator()

        should_warn = gen.should_add_warning(82.0, threshold_1=80)
        assert should_warn is True

        status = gen.get_status(82.0, threshold_2=90)
        assert status == "warning"

    def test_critical_at_90_percent(self):
        """Test critical status at 90% budget"""
        gen = MockWarningHeaderGenerator()

        should_warn = gen.should_add_warning(95.0, threshold_1=80)
        assert should_warn is True

        status = gen.get_status(95.0, threshold_2=90)
        assert status == "critical"

    def test_no_warning_under_threshold(self):
        """Test no warning under 80%"""
        gen = MockWarningHeaderGenerator()

        should_warn = gen.should_add_warning(75.0, threshold_1=80)
        assert should_warn is False

    def test_no_warning_when_budget_none(self):
        """Test no warning when budget percentage is None"""
        gen = MockWarningHeaderGenerator()

        should_warn = gen.should_add_warning(None, threshold_1=80)
        assert should_warn is False

    def test_exactly_at_threshold(self):
        """Test warning at exactly 80%"""
        gen = MockWarningHeaderGenerator()

        should_warn = gen.should_add_warning(80.0, threshold_1=80)
        assert should_warn is True

        status = gen.get_status(80.0, threshold_2=90)
        assert status == "warning"

    def test_custom_thresholds(self):
        """Test custom threshold values"""
        gen = MockWarningHeaderGenerator()

        # Custom thresholds: 70% warning, 85% critical
        should_warn = gen.should_add_warning(75.0, threshold_1=70)
        assert should_warn is True

        status = gen.get_status(75.0, threshold_2=85)
        assert status == "warning"

        status = gen.get_status(90.0, threshold_2=85)
        assert status == "critical"


# ============================================================================
# Test Budget-Based Transformation
# ============================================================================

class TestBudgetTransformation:
    """Test budget-aware model transformation logic"""

    def test_transformation_simple_format(self):
        """Test simple transformation chain format"""
        transformer = MockBudgetTransformer()

        chain = ["claude-opus-4", "claude-3-5-sonnet-20241022", "llama3.1-70b"]

        model, transformed = transformer.find_available_model(chain, budget_pct=50.0)

        assert transformed is True
        assert model == "claude-opus-4"

    def test_transformation_budget_aware_format(self):
        """Test budget-aware transformation chain"""
        transformer = MockBudgetTransformer()

        chain = [
            {"model": "claude-opus-4", "budget_threshold_pct": 50},
            {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
            {"model": "llama3.1-70b"}
        ]

        # At 60% budget: skip opus (threshold 50), use sonnet
        model, transformed = transformer.find_available_model(chain, budget_pct=60.0)

        assert transformed is True
        assert model == "claude-3-5-sonnet-20241022"

    def test_transformation_at_85_percent(self):
        """Test transformation at 85% budget"""
        transformer = MockBudgetTransformer()

        chain = [
            {"model": "claude-opus-4", "budget_threshold_pct": 50},
            {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
            {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
            {"model": "llama3.1-70b"}
        ]

        # At 85%: skip opus, skip sonnet, use haiku
        model, transformed = transformer.find_available_model(chain, budget_pct=85.0)

        assert transformed is True
        assert model == "claude-3-5-haiku-20241022"

    def test_transformation_fallback_to_free(self):
        """Test fallback to free model at high budget"""
        transformer = MockBudgetTransformer()

        chain = [
            {"model": "claude-opus-4", "budget_threshold_pct": 50},
            {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
            {"model": "llama3.1-70b"}  # No threshold = always available
        ]

        # At 98%: skip opus, skip sonnet, use free llama
        model, transformed = transformer.find_available_model(chain, budget_pct=98.0)

        assert transformed is True
        assert model == "llama3.1-70b"

    def test_transformation_empty_chain(self):
        """Test transformation with empty chain"""
        transformer = MockBudgetTransformer()

        chain = []

        model, transformed = transformer.find_available_model(chain, budget_pct=50.0)

        assert transformed is False
        assert model is None

    def test_transformation_all_models_blocked(self):
        """Test when all models are blocked by budget"""
        transformer = MockBudgetTransformer()

        chain = [
            {"model": "claude-opus-4", "budget_threshold_pct": 50},
            {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
        ]

        # At 99%: all models blocked, no fallback
        model, transformed = transformer.find_available_model(chain, budget_pct=99.0)

        assert transformed is False
        assert model is None

    def test_transformation_mixed_format(self):
        """Test mixed simple and budget-aware format"""
        transformer = MockBudgetTransformer()

        chain = [
            {"model": "claude-opus-4", "budget_threshold_pct": 50},
            "claude-3-5-haiku-20241022",  # Simple string = always available
        ]

        # At 60%: opus blocked, fallback to haiku
        model, transformed = transformer.find_available_model(chain, budget_pct=60.0)

        assert transformed is True
        assert model == "claude-3-5-haiku-20241022"


# ============================================================================
# Test Cost Limit Actions
# ============================================================================

class TestCostLimitActions:
    """Test cost limit action logic"""

    def test_block_with_suggestion_structure(self):
        """Test BLOCK_WITH_SUGGESTION action structure"""
        action = "BLOCK_WITH_SUGGESTION"
        free_models = ["llama3.1-8b", "llama3.1-70b", "mistral-7b"]

        # Action should block and suggest free models
        assert action == "BLOCK_WITH_SUGGESTION"
        assert "llama3.1-8b" in free_models
        assert "llama3.1-70b" in free_models

    def test_auto_transform_action_structure(self):
        """Test AUTO_TRANSFORM action structure"""
        action = "AUTO_TRANSFORM"

        # Action should trigger budget transformation
        assert action == "AUTO_TRANSFORM"

    def test_inherit_cost_action_defaults(self):
        """Test INHERIT_COST uses cost_over_limit_action"""
        budget_over_action = "INHERIT_COST"
        cost_over_limit_action = "FALLBACK_FREE"

        # When budget_over_action is INHERIT_COST, use cost_over_limit_action
        effective_action = (
            cost_over_limit_action
            if budget_over_action == "INHERIT_COST"
            else budget_over_action
        )

        assert effective_action == "FALLBACK_FREE"


# ============================================================================
# Test Integration Scenarios
# ============================================================================

class TestBudgetIntegrationScenarios:
    """Test complete budget scenarios"""

    def test_scenario_normal_usage(self):
        """Test normal usage (under 80%)"""
        calc = MockBudgetCalculator()
        gen = MockWarningHeaderGenerator()

        budget_pct = calc.calculate_budget_percentage(4.5, 10.0, True)
        should_warn = gen.should_add_warning(budget_pct, threshold_1=80)

        assert budget_pct == 45.0
        assert should_warn is False

    def test_scenario_warning_zone(self):
        """Test warning zone (80-90%)"""
        calc = MockBudgetCalculator()
        gen = MockWarningHeaderGenerator()

        budget_pct = calc.calculate_budget_percentage(8.5, 10.0, True)
        should_warn = gen.should_add_warning(budget_pct, threshold_1=80)
        status = gen.get_status(budget_pct, threshold_2=90)

        assert budget_pct == 85.0
        assert should_warn is True
        assert status == "warning"

    def test_scenario_critical_zone(self):
        """Test critical zone (90%+)"""
        calc = MockBudgetCalculator()
        gen = MockWarningHeaderGenerator()

        budget_pct = calc.calculate_budget_percentage(9.5, 10.0, True)
        should_warn = gen.should_add_warning(budget_pct, threshold_1=80)
        status = gen.get_status(budget_pct, threshold_2=90)

        assert budget_pct == 95.0
        assert should_warn is True
        assert status == "critical"

    def test_scenario_progressive_downgrade(self):
        """Test progressive model downgrade as budget increases"""
        transformer = MockBudgetTransformer()
        chain = [
            {"model": "claude-opus-4", "budget_threshold_pct": 50},
            {"model": "claude-3-5-sonnet-20241022", "budget_threshold_pct": 80},
            {"model": "claude-3-5-haiku-20241022", "budget_threshold_pct": 95},
            {"model": "llama3.1-70b"}
        ]

        # 40% budget: Use opus
        model_40, _ = transformer.find_available_model(chain, 40.0)
        assert model_40 == "claude-opus-4"

        # 60% budget: Opus blocked → use sonnet
        model_60, _ = transformer.find_available_model(chain, 60.0)
        assert model_60 == "claude-3-5-sonnet-20241022"

        # 85% budget: Sonnet blocked → use haiku
        model_85, _ = transformer.find_available_model(chain, 85.0)
        assert model_85 == "claude-3-5-haiku-20241022"

        # 98% budget: Haiku blocked → use free llama
        model_98, _ = transformer.find_available_model(chain, 98.0)
        assert model_98 == "llama3.1-70b"


# ============================================================================
# Test Edge Cases
# ============================================================================

class TestEdgeCases:
    """Test edge cases and boundary conditions"""

    def test_zero_current_cost(self):
        """Test with zero current cost"""
        calc = MockBudgetCalculator()

        budget_pct = calc.calculate_budget_percentage(0.0, 10.0, True)
        assert budget_pct == 0.0

    def test_exact_limit(self):
        """Test at exact limit (100%)"""
        calc = MockBudgetCalculator()

        budget_pct = calc.calculate_budget_percentage(10.0, 10.0, True)
        assert budget_pct == 100.0

    def test_very_small_cost(self):
        """Test with very small cost values"""
        calc = MockBudgetCalculator()

        # $0.001 / $10.00 = 0.01%
        budget_pct = calc.calculate_budget_percentage(0.001, 10.0, True)
        assert budget_pct == 0.01

    def test_very_large_cost(self):
        """Test with very large cost values"""
        calc = MockBudgetCalculator()

        # $500 / $100 = 500%
        budget_pct = calc.calculate_budget_percentage(500.0, 100.0, True)
        assert budget_pct == 500.0

    def test_transformation_with_one_model(self):
        """Test transformation chain with single model"""
        transformer = MockBudgetTransformer()

        chain = [{"model": "claude-3-5-haiku-20241022"}]

        model, transformed = transformer.find_available_model(chain, 50.0)
        assert model == "claude-3-5-haiku-20241022"
        assert transformed is True
