"""הרכבה מרכזית של שירותי התקציב — מקום אחד לכל התלויות.

לפני כן כל נקודת כניסה (הקונטרולר וג'וב הבנייה החודשי) הרכיבה בעצמה
שרשרת ארוכה של repositories ו-services. שינוי בחתימה של שירות אחד חייב
היה להתעדכן בכל מקום בנפרד, ושני המסלולים החלו להתבדל זה מזה.
כאן מרכיבים הכול פעם אחת לפי session, וכל נקודת כניסה מבקשת את מה שהיא
צריכה: `build_plan_service(session)` או `build_monthly_services(session)`.
"""
from repositories.core.CategoryStandard import CategoryStandardRepository
from repositories.core.UserCategoryGoalRepository import UserCategoryGoalRepository
from repositories.core.UserCategoryPreferenceRepository import UserCategoryPreferenceRepository
from repositories.core.UserSavingGoalRepository import UserSavingGoalRepository
from repositories.core.Users import UserRepository
from repositories.Finance.BudgetPlanRepository import BudgetPlanRepository
from repositories.Finance.BudgetRepository import BudgetRepository
from repositories.Finance.FinancialRepository import FinancialRepository
from repositories.system.EarlyWarningAlert import EarlyWarningAlertRepository
from repositories.system.MonthlyExpensesSummary import MonthlyExpensesSummaryRepository
from repositories.system.SpecialPeriodSummary import SpecialPeriodSummaryRepository
from services.Finance.BehaviorStressService import BehaviorStressService
from services.Finance.BudgetBuilderService import BudgetBuilderService
from services.Finance.BudgetPlanService import BudgetPlanService
from services.Finance.CategoryBehaviorService import CategoryBehaviorService
from services.Finance.CutAllocationService import CutAllocationService
from services.Finance.CutRankingService import CutRankingService
from services.Finance.EarlyWarningService import EarlyWarningService
from services.Finance.FinancialHealthService import FinancialHealthService
from services.Finance.FinancialStressService import FinancialStressService
from services.Finance.GradualBudgetService import GradualBudgetService
from services.Finance.HolidayAdjustmentService import HolidayAdjustmentService
from services.Finance.budget_service import BudgetService
from services.core.UserSavingGoalService import UserSavingGoalService
from services.system.MonthlyExpensesSummary import MonthlyExpensesSummaryService
from services.system.RecommendationTextService import RecommendationTextService
from services.system.SpecialPeriodSummary import SpecialPeriodService


def build_plan_service(session):
    """מרכיב BudgetPlanService מלא ומחזיר אותו יחד עם השכבה שמשמשת את
    הקונטרולר: (budget_plan_service, plan_repository, early_warning_service)."""
    budget_repo = BudgetRepository(session)
    preference_repo = UserCategoryPreferenceRepository(session)
    standard_repo = CategoryStandardRepository(session)
    saving_repo = UserSavingGoalRepository(session)
    monthly_repo = MonthlyExpensesSummaryRepository(session)
    alert_repo = EarlyWarningAlertRepository(session)
    plan_repo = BudgetPlanRepository(session)
    financial_repo = FinancialRepository(session)

    budget_service = BudgetService(budget_repo)
    analysis_service = MonthlyExpensesSummaryService(monthly_repo)
    financial_health_service = FinancialHealthService(
        FinancialStressService(financial_repo, analysis_service),
        BehaviorStressService(financial_repo, analysis_service),
        financial_repo,
    )
    ranking_service = CutRankingService(
        budget_service=budget_service,
        preference_repo=preference_repo,
        standard_repo=standard_repo,
        analysis_service=analysis_service,
    )
    allocation_service = CutAllocationService(
        budget_service=budget_service,
        saving_repo=saving_repo,
        standard_repo=standard_repo,
    )
    early_warning_service = EarlyWarningService(
        session=session,
        alert_repo=alert_repo,
    )

    service = BudgetPlanService(
        budget_service=budget_service,
        cut_ranking_service=ranking_service,
        cut_allocation_service=allocation_service,
        builder_service=BudgetBuilderService(),
        recommendation_service=RecommendationTextService(),
        early_warning_service=early_warning_service,
        budget_plan_repository=plan_repo,
        financial_health_service=financial_health_service,
        user_repository=UserRepository(session),
    )
    return service, plan_repo, early_warning_service


def build_monthly_services(session):
    """מרכיב את השירותים של הבנייה החודשית (GradualBudgetService)
    ומחזיר (gradual_service, plan_repository, saving_goal_service)."""
    budget_repo = BudgetRepository(session)
    preference_repo = UserCategoryPreferenceRepository(session)
    standard_repo = CategoryStandardRepository(session)
    monthly_repo = MonthlyExpensesSummaryRepository(session)
    plan_repo = BudgetPlanRepository(session)
    saving_goal_repo = UserSavingGoalRepository(session)

    special_period_service = SpecialPeriodService(SpecialPeriodSummaryRepository(session))
    budget_service = BudgetService(budget_repo)
    monthly_service = MonthlyExpensesSummaryService(monthly_repo, special_period_service)

    gradual_service = GradualBudgetService(
        session=session,
        budget_service=budget_service,
        monthly_analysis_service=monthly_service,
        behavior_stress_service=BehaviorStressService(monthly_repo, monthly_service),
        category_behavior_service=CategoryBehaviorService(),
        holiday_adjustment_service=HolidayAdjustmentService(session),
        special_period_service=special_period_service,
        budget_plan_repository=plan_repo,
        user_goal_repo=UserCategoryGoalRepository(session),
        preference_repo=preference_repo,
        standard_repo=standard_repo,
    )
    return gradual_service, plan_repo, UserSavingGoalService(saving_goal_repo)
