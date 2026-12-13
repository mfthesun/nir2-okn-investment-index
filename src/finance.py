"""Расчет капитальных вложений и срока окупаемости.

Реализует формулу и коэффициенты, приведенные в подразделе 1.3 отчета о НИР 2.
Базовая удельная стоимость работ по сохранению задается извне: общедоступных
укрупненных нормативов такой стоимости не существует, поэтому расчет ведется
по сетке значений с последующим анализом чувствительности.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

REFERENCE_DIR = Path(__file__).resolve().parent.parent / "data" / "reference"


def load_coefficients(path: Path | None = None) -> dict:
    """
    Loads coefficients from a JSON file.

        Used to obtain reference coefficient values (for example, calculation weights) that are stored outside the code so they can be adjusted without modifying the source.

        Args:
            path: Path to the JSON file containing coefficients. Defaults to coefficients.json in REFERENCE_DIR when omitted or None.

        Returns:
            dict: The coefficients loaded from the JSON file.
    """
    path = path or REFERENCE_DIR / "coefficients.json"
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def wear_coefficient(criteria_confirmed: int, has_critical: bool, coeff: dict) -> float:
    """
    Determines the wear coefficient from configuration values based on the number of confirmed criteria or the presence of a critical condition.

            If has_critical is True, the critical wear coefficient is returned directly, bypassing the count lookup. Otherwise, the method coerces criteria_confirmed to int (truncating any fractional part) and converts it to a string key to retrieve the corresponding value from the configuration. This indirection keeps the coefficients data-driven: the key-to-value mapping can be adjusted in the configuration without changing the method.

            Args:
                criteria_confirmed: Number of confirmed criteria used as a lookup key
                    in the wear configuration. Expected to be in the range 3-6; any
                    value outside that range is invalid.
                has_critical: Whether a critical condition is present. If True, the
                    critical coefficient is returned instead of looking up the count.
                coeff: Configuration dictionary containing wear coefficients under
                    coeff["wear"]["values"], including the "critical_7_9" entry.

            Returns:
                float: The wear coefficient selected for the critical condition or the
                    given number of confirmed criteria.

            Raises:
                ValueError: If has_critical is False and the stringified
                    criteria_confirmed key is not found in coeff["wear"]["values"].
    """
    if has_critical:
        return coeff["wear"]["values"]["critical_7_9"]
    key = str(int(criteria_confirmed))
    if key not in coeff["wear"]["values"]:
        raise ValueError(
            f"число подтвержденных критериев {criteria_confirmed} вне диапазона 3-6"
        )
    return coeff["wear"]["values"][key]


def protection_coefficient(coverage: str, coeff: dict) -> float:
    """
    Gets the protection coefficient for a given coverage level.

            Serves as the single point of access to the nested coefficients mapping so
            callers do not hardcode the internal structure of coeff; a missing
            coverage level raises a KeyError.

            Args:
                coverage: The coverage level used as a key to look up the coefficient.
                coeff: A nested mapping of coefficients, from which the protection value for the given coverage is retrieved.

            Returns:
                The protection coefficient for the specified coverage.
    """
    return coeff["protection"]["values"][coverage]


def risk_coefficient(flags: dict, coeff: dict) -> float:
    """
    Совокупный коэффициент риска как произведение применимых множителей.

          Множитель за характер обследования применяется всегда: и акт отнесения,
          и акт технического состояния составляются по результатам визуального
          осмотра. Остальные множители (аварийные конструкции, просроченная
          документация, судебные споры) подключаются только при наличии
          соответствующего признака в flags. Произведение ограничивается сверху
          значением cap, чтобы совокупный риск не превышал заданный потолок.

          Args:
              flags: признаки объекта; ключи ``survey``, ``emergency_structures``,
                  ``overdue``, ``litigation``. Для ``survey`` при отсутствии ключа
                  по умолчанию используется значение "visual_accessible"
                  (визуально доступное обследование).
              coeff: таблица множителей; содержит словарь ``risk`` с вариантами
                  множителя обследования по ключу ``survey``, множителями
                  ``emergency_structures``, ``overdue``, ``litigation`` и
                  верхней границей ``cap``.

          Returns:
              Итоговый коэффициент риска, не превышающий ``coeff["risk"]["cap"]``.
    """
    risk = coeff["risk"]
    value = risk["survey"][flags.get("survey", "visual_accessible")]
    if flags.get("emergency_structures"):
        value *= risk["emergency_structures"]
    if flags.get("overdue"):
        value *= risk["overdue"]
    if flags.get("litigation"):
        value *= risk["litigation"]
    return min(value, risk["cap"])


@dataclass
class FinanceResult:
    """
    Represents the outcome of a financial calculation or analysis, encapsulating the computed results and related financial data for further processing.

          A container class that holds the outcomes produced by financial
          operations, making it easy to pass, inspect, and reuse computed values
          throughout the codebase.

          Attributes:
              value: The primary monetary or numeric outcome of the calculation.
              currency: The currency associated with the monetary value.
              metadata: Additional contextual information about the result.
    """
    coefficient_product: float
    unit_capex_thousand_rub: float
    capex_rub: float
    cadastral_to_capex: float
    payback_years: float


def compute(obj: dict, base_unit_cost_thousand_rub: float,
            coeff: dict | None = None) -> FinanceResult:
    """
    Computes capital expenditure (CAPEX), cadastral-to-CAPEX ratio, and payback period for an object.

            The product of the wear, protection, and risk coefficients adjusts the base unit CAPEX for the object's condition, protection coverage, and risk profile. Total CAPEX is the adjusted unit cost multiplied by the object area. Annual income is estimated from the useful area, obtained by scaling the total area with the finance configuration's useful-area ratio, so that only the portion of area assumed to generate revenue contributes to the payback estimate.

            Args:
                obj: Mapping of object attributes and financial inputs. It must contain confirmed wear criteria (criteria_confirmed), protection coverage level 5.1 (indicators["5.1"]), area_sqm, cadastral values of the building and plot in rubles (cadastral_value_building_rub and cadastral_value_plot_rub), and annual revenue per square meter in thousand rubles (revenue_per_sqm_year_thousand_rub). The optional has_critical_criteria and risk_flags entries default to False and an empty mapping, respectively.
                base_unit_cost_thousand_rub: Base unit capital cost per square meter in
                    thousand rubles before adjustment by the combined coefficient.
                coeff: Nested mapping of calculation coefficients, including the useful-area
                    ratio under finance["useful_area_ratio"]. If omitted, None, or empty,
                    coefficients are loaded from the default configuration file.

            Returns:
                FinanceResult: A result object containing the combined coefficient product
                    rounded to 3 decimal places, adjusted unit CAPEX in thousand rubles
                    rounded to 1 decimal place, total CAPEX in rubles rounded to the
                    nearest ruble, cadastral-to-CAPEX ratio rounded to 3 decimal places,
                    and payback period in years rounded to 1 decimal place. The ratio is
                    0.0 when total CAPEX is zero, and payback is infinity when annual
                    income is zero.
    """
    coeff = coeff or load_coefficients()

    k_wear = wear_coefficient(
        obj["criteria_confirmed"],
        obj.get("has_critical_criteria", False),
        coeff,
    )
    k_prot = protection_coefficient(obj["indicators"]["5.1"], coeff)
    k_risk = risk_coefficient(obj.get("risk_flags", {}), coeff)
    product = k_wear * k_prot * k_risk

    area = obj["area_sqm"]
    unit_capex = base_unit_cost_thousand_rub * product
    capex = unit_capex * 1000 * area

    cadastral = obj["cadastral_value_building_rub"] + obj["cadastral_value_plot_rub"]
    ratio = cadastral / capex if capex else 0.0

    useful_area = area * coeff["finance"]["useful_area_ratio"]
    annual_income = useful_area * obj["revenue_per_sqm_year_thousand_rub"] * 1000
    payback = capex / annual_income if annual_income else float("inf")

    return FinanceResult(
        coefficient_product=round(product, 3),
        unit_capex_thousand_rub=round(unit_capex, 1),
        capex_rub=round(capex, 0),
        cadastral_to_capex=round(ratio, 3),
        payback_years=round(payback, 1),
    )


def sensitivity_grid(coeff: dict | None = None) -> list:
    """
    Return the base unit cost grid used for financial sensitivity analysis.

        The grid is read directly from the coefficient mapping so sensitivity
        analysis uses the configured baseline cost assumptions without recalculating
        or modifying them.

        Args:
            coeff: Coefficient mapping containing the grid. If omitted or empty,
                coefficients are loaded automatically from the default source.

        Returns:
            list: The base unit cost grid in thousand RUB per square meter.
    """
    coeff = coeff or load_coefficients()
    return coeff["finance"]["base_unit_cost_grid_thousand_rub_per_sqm"]
