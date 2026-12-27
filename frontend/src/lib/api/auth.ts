import { get, post, put } from "./client";
import type { LoginResponse, UserOut } from "#lib/types.ts";

export const authApi = {
  register: (body: { username: string; password: string }) =>
    post("/auth/register", body) as Promise<UserOut>,

  /** (To sign in, `authStore.signIn`, which keeps the login.) */
  login: (username: string, password: string, deviceToken: string | null) =>
    post(
      "/auth/login",
      new URLSearchParams({ username, password, grant_type: "password" }),
      {
        "Content-Type": "application/x-www-form-urlencoded",
        ...(deviceToken ? { "X-Device-Token": deviceToken } : {}),
      },
    ) as Promise<LoginResponse>,

  me: () => get("/auth/me") as Promise<UserOut>,

  registrationStatus: () =>
    get("/auth/registration-status") as Promise<{
      registration_enabled: boolean;
      first_user: boolean;
      demo: { username: string; password: string } | null;
    }>,

  /** Changes the password, which ends every login but this one. */
  changePassword: (currentPassword: string, newPassword: string) =>
    put("/auth/change-password", {
      current_password: currentPassword,
      new_password: newPassword,
    }),

  updateUsername: (newUsername: string) =>
    put("/auth/username", { new_username: newUsername }) as Promise<UserOut>,
};
