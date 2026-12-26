import { createRouter, createWebHistory } from "vue-router";
import { setOnUnauthorized } from "../api/client";
import { authStore } from "../stores/auth";
import AdminLayout from "../layouts/AdminLayout.vue";
import LoginView from "../views/LoginView.vue";
import OverviewView from "../views/OverviewView.vue";
import TenantsView from "../views/TenantsView.vue";
import CdksView from "../views/CdksView.vue";
import RoutesView from "../views/RoutesView.vue";
import LedgerView from "../views/LedgerView.vue";
import MessagesView from "../views/MessagesView.vue";

const router = createRouter({
  history: createWebHistory("/admin/"),
  routes: [
    {
      path: "/login",
      name: "login",
      component: LoginView,
      meta: { public: true },
    },
    {
      path: "/",
      component: AdminLayout,
      redirect: "/overview",
      children: [
        { path: "overview", name: "overview", component: OverviewView },
        { path: "tenants", name: "tenants", component: TenantsView },
        { path: "cdks", name: "cdks", component: CdksView },
        { path: "routes", name: "routes", component: RoutesView },
        { path: "messages", name: "messages", component: MessagesView },
        { path: "ledger", name: "ledger", component: LedgerView },
      ],
    },
    {
      path: "/:pathMatch(.*)*",
      redirect: "/overview",
    },
  ],
});

router.beforeEach(async (to) => {
  const isAuthed = await authStore.checkSession();
  if (to.meta.public) {
    if (to.name === "login" && isAuthed) {
      return { name: "overview" };
    }
    return true;
  }
  if (!isAuthed) {
    return {
      name: "login",
      query: to.fullPath && to.fullPath !== "/overview" ? { redirect: to.fullPath } : {},
    };
  }
  return true;
});

setOnUnauthorized(() => {
  authStore.markUnauthenticated();
  const current = router.currentRoute.value;
  if (current.name !== "login") {
    router.push({
      name: "login",
      query: current.fullPath ? { redirect: current.fullPath } : {},
    });
  }
});

export default router;
