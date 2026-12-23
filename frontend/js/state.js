/** 全局前端状态管理 */

export const AppState = {
  page: "dashboard",
  workspace: "demo",
  as_of: "2026-12-22",
  window_days: 7,
  watch_threshold: 3,
  focus_threshold: 5,
  only_regional_cats: true,
  bootstrap: null,
  dashboard: null,
  selectedPair: null, // { region_id, fault_group }
  spatialView: "map", // map | matrix
  filters: {
    level: "alert", // alert | all | 重点预警 | 关注 | 苗头 | 常规
    county: "全部",
    scene: "全部",
    keyword: "",
  },
};

export function queryParams() {
  return {
    workspace: AppState.workspace,
    as_of: AppState.as_of,
    window_days: AppState.window_days,
    watch_threshold: Math.min(AppState.watch_threshold, AppState.focus_threshold),
    focus_threshold: AppState.focus_threshold,
    only_regional_cats: AppState.only_regional_cats,
  };
}
