import { reactive } from "vue";
import { adminLogin, adminLogout, adminMe } from "../api/client";

export const authStore = reactive({
  authenticated: false,
  checked: false,

  async checkSession(force = false): Promise<boolean> {
    if (this.checked && !force) {
      return this.authenticated;
    }
    try {
      await adminMe();
      this.authenticated = true;
    } catch {
      this.authenticated = false;
    } finally {
      this.checked = true;
    }
    return this.authenticated;
  },

  async login(token: string, remember: boolean): Promise<void> {
    await adminLogin(token, remember);
    this.authenticated = true;
    this.checked = true;
  },

  async logout(): Promise<void> {
    try {
      await adminLogout();
    } finally {
      this.authenticated = false;
      this.checked = true;
    }
  },

  markUnauthenticated(): void {
    this.authenticated = false;
    this.checked = true;
  },
});
