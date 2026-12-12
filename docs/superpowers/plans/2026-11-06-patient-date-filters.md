# Patient Date Filters Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans inline; user authorized implementation without further questions.

**Goal:** 提供两组日期筛选及指定八列患者列表。
**Architecture:** WorkstationView维护日期草稿与已提交条件，复用 usePatients 搜索与分页；PatientTable增加筛选插槽及列。
**Tech Stack:** Vue 3、Element Plus、Playwright。
**Spec:** docs/superpowers/specs/2026-11-06-patient-date-filters-design.md

## Global Constraints
- 复用 AppDateInput、AppTable、现有后端筛选接口，不新增组件或Token。
- 日期北京时间整日、支持单侧和组合、分页保留条件、查询清空选中。

## Review Focus
- 不合法和逆序日期不提交。
- 姓名即时搜索不覆盖已提交日期，日期草稿不影响翻页。
- 新建/重置取消待执行搜索并清空日期错误。
- 序号在第二页从21开始，空值和长疾病名称可读。
- 360px视口输入可达，横向滚动仅在表格内。

### Task 1: 列表与筛选
**Files:** frontend/src/views/WorkstationView.vue、frontend/src/components/patients/PatientTable.vue、frontend/tests/patient-date-filters.spec.ts、docs/UI/ui-tokens.md。
**Interfaces:** PatientTable `filters` slot；沿用 `search(PatientFilters)`、`load(page)`。
- [x] 编写日期筛选、表格列、分页序号和窄屏测试，运行确认失败。
- [x] 添加日期草稿/提交/重置和表格列，复用现有控件与Token。
- [x] 执行患者相关浏览器测试、现有后端日期测试、ui:check、生产构建。
- [x] 实际宽窄屏截图检查并审查变更，更新验证记录。

## 执行与验证

原八列表头测试失败后实现。截图发现360px卡片裁切，增加控件在卡片内部及表格高度断言，观察失败后调整窄屏最小行高。23项患者/采集工作区浏览器回归通过，随后8项日期专项（含1920、1440、800、360px截图）通过；27项后端患者测试通过。UI检查、类型检查、生产构建与git diff --check通过；Impeccable机械检查无发现，独立审查无阻断。复用现有组件和Token，无新增依赖/后端产品代码。未做Windows客户端与真实硬件验证。验证截图位于本机.runtime/patient-filters。
