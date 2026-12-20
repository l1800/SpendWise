// טעינת נתוני לוח הבקרה — פונקציה טהורה, נבדקת בנפרד מה-UI.
// העקרון: מציגים אך ורק נתוני אמת מהשרת. כשל בכל בקשה → null,
// ולעולם לא מספרי דמה או אפסים שמתחזים לנתוני המשפחה.

export type Category = { category_id: number; category_name: string; total_amount: number; is_essential: boolean; recommended_budget: number }
export type Alert = { alert_id?: number; category_name?: string; message?: string; severity?: string }
export type DashboardData = { totalIncome: number; fixedCosts: number; netBudget: number; stressScore: number; explanation: string; categories: Category[]; transactions: never[]; alerts: Alert[] }

export const emptyData = (): DashboardData => ({
  totalIncome: 0, fixedCosts: 0, netBudget: 0, stressScore: 0, explanation: '',
  categories: [], transactions: [], alerts: [],
})

type Numberish = unknown
const numberFrom = (value: Numberish, fallback = 0) => (Number.isFinite(Number(value)) ? Number(value) : fallback)
const asRows = (value: unknown): Record<string, unknown>[] => (Array.isArray(value) ? (value as Record<string, unknown>[]) : [])

export type Loaded = {
  data: DashboardData
  goals: Record<string, unknown>[]
  expenseTypes: { id: number; name: string }[]
  incomeCategories: { id: number; name: string }[]
  incomeFrequencyId: number | null
  connection: 'live' | 'partial' | 'error'
}

/** ממזג את תוצאות עשרת הקריאות לתצוגה אחת, בלי להמציא ערכים חסרים. */
export function mergeDashboard(
  results: PromiseSettledResult<unknown>[],
  familySize: number,
): Loaded {
  const value = (index: number) => (results[index].status === 'fulfilled' ? results[index].value : null)
  const failed = results.filter((result) => result.status === 'rejected').length
  const net = value(0) as Record<string, unknown> | null
  const expenseSummary = value(1) as Record<string, unknown> | null
  const stress = value(2) as Record<string, unknown> | null
  const standards = value(3) as Record<string, unknown> | null
  const catalog = value(9) as { categories?: unknown } | null

  const goals = results[8]?.status === 'fulfilled' ? asRows(value(8)) : []
  const essential = Boolean(net && expenseSummary && stress)
  if (!essential) {
    return { data: emptyData(), goals, expenseTypes: [], incomeCategories: [], incomeFrequencyId: null, connection: 'error' }
  }
  const expenseTypes = asRows(value(4)).map((row) => ({ id: numberFrom(row.ExpenseTypeId), name: String(row.ExpenseTypeName ?? '') }))
  const incomeCategories = asRows(value(5)).map((row) => ({ id: numberFrom(row.category_id), name: String(row.category_name ?? '') }))
  const frequencies = asRows(value(6))
  const alerts = asRows(value(7)) as unknown as Alert[]

  const spentByCategory = new Map<number, number>()
  asRows(expenseSummary?.categories).forEach((category) => {
    const id = numberFrom(category.category_id)
    spentByCategory.set(id, (spentByCategory.get(id) ?? 0) + numberFrom(category.total_amount))
  })
  const standardByCategory = new Map(
    asRows(standards?.standards).map((row) => [numberFrom(row.category_id), numberFrom(row.recommended_budget)]),
  )
  const catalogRows = asRows(catalog?.categories)
  const rows = catalogRows.length ? catalogRows : asRows(expenseSummary?.categories)
  const categories: Category[] = rows.map((row) => {
    const id = numberFrom(row.category_id)
    const perPerson = numberFrom(row.amount_per_person)
    // היעד: הדירוג המחושב מהשרת, ואם חסר — לנפש × נפשות (כמו household_catalog).
    const fromRow = numberFrom(row.recommended_budget) || perPerson * familySize
    const recommended = standardByCategory.get(id) ?? fromRow
    return {
      category_id: id,
      category_name: String(row.category_name ?? 'קטגוריה'),
      is_essential: Boolean(row.is_essential),
      total_amount: spentByCategory.get(id) ?? 0,
      recommended_budget: recommended || perPerson * familySize,
    }
  })

  return {
    data: {
      totalIncome: numberFrom(net?.total_income),
      fixedCosts: numberFrom(net?.fixed_costs),
      netBudget: numberFrom(net?.net_budget),
      stressScore: numberFrom(stress?.['ציון'] ?? stress?.score),
      explanation: String(stress?.explanation ?? ''),
      categories,
      transactions: [],
      alerts,
    },
    goals,
    expenseTypes,
    incomeCategories,
    incomeFrequencyId: frequencies[0] ? numberFrom(frequencies[0].frequency_id) : null,
    connection: failed === 0 && net && expenseSummary && catalog ? 'live' : 'partial',
  }
}
