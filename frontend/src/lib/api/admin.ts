import { get, post, put, patch, del } from "./client";
import type { UserOut, UserLibraryAccess } from "#lib/types.ts";

export const adminApi = {
  // Users
  getUsers: () => get("/admin/users") as Promise<UserOut[]>,

  getUser: (userId: string) =>
    get(`/admin/users/${userId}`) as Promise<UserOut>,

  createUser: (data: { username: string; password: string }) =>
    post("/admin/users", data) as Promise<UserOut>,

  updateRole: (userId: string, role: string) =>
    put(`/admin/users/${userId}/role`, { role }),

  resetPassword: (userId: string, newPassword: string) =>
    put(`/admin/users/${userId}/password`, { new_password: newPassword }),

  deleteUser: (userId: string) => del(`/admin/users/${userId}`),

  updatePermissions: (
    userId: string,
    data: { can_download?: boolean; can_upload?: boolean },
  ) => put(`/admin/users/${userId}/permissions`, data) as Promise<UserOut>,

  getLibraryAccess: (userId: string) =>
    get(`/admin/users/${userId}/library-access`) as Promise<
      UserLibraryAccess[]
    >,

  /** Close these libraries to a user, or open them; what they see then.
   *  The server takes the whole list, so it is read anew first: a library
   *  the caller does not know of, made meanwhile, is left as it is. */
  setLibraryAccess: async (
    userId: string,
    libraryIds: string[],
    excluded: boolean,
  ): Promise<UserLibraryAccess[]> => {
    const changed = new Set(libraryIds);
    const access = (await adminApi.getLibraryAccess(userId)).map((a) =>
      changed.has(a.library_id) ? { ...a, excluded } : a,
    );
    await put(`/admin/users/${userId}/library-access`, {
      excluded_library_ids: access
        .filter((a) => a.excluded)
        .map((a) => a.library_id),
    });
    return access;
  },

  // Stats
  getStats: () =>
    get("/admin/stats") as Promise<import("#lib/types.ts").AdminStats>,

  // Calibre integration
  getCalibreLibraries: () =>
    get("/admin/calibre/libraries") as Promise<
      import("#lib/types.ts").CalibreLibraryInfo[]
    >,

  linkCalibreLibrary: (data: {
    calibre_path: string;
    name?: string;
    mode?: "sync" | "copy";
    open_to_new_users?: boolean;
  }) =>
    post("/admin/calibre/libraries", data) as Promise<{
      library_id: string;
    }>,

  previewCalibreCopy: (libraryId: string) =>
    get(`/admin/calibre/libraries/${libraryId}/copy`) as Promise<
      import("#lib/types.ts").CalibreCopyPreview
    >,

  copyCalibreLibrary: (libraryId: string, skipUnreadable = false) =>
    post(`/admin/calibre/libraries/${libraryId}/copy`, {
      skip_unreadable: skipUnreadable,
    }),

  syncCalibreLibrary: (libraryId: string) =>
    post(`/admin/calibre/libraries/${libraryId}/sync`, {}),

  updateCalibreLibrary: (libraryId: string, data: { auto_sync: boolean }) =>
    patch(`/admin/calibre/libraries/${libraryId}`, data) as Promise<{
      id: string;
      auto_sync: boolean;
    }>,

  getCalibreLibraryStatus: (libraryId: string) =>
    get(`/admin/calibre/libraries/${libraryId}/status`) as Promise<
      import("#lib/types.ts").CalibreLibraryStatus
    >,

  // App Settings
  getSettings: () =>
    get("/admin/settings") as Promise<import("#lib/types.ts").AdminSettings>,

  updateSettings: (data: Partial<import("#lib/types.ts").AdminSettings>) =>
    put("/admin/settings", data) as Promise<
      import("#lib/types.ts").AdminSettings
    >,

  getAiModels: (provider: string) =>
    get(`/admin/ai/models?provider=${provider}`) as Promise<
      { id: string; name: string }[]
    >,

  buildSearchIndex: () =>
    post("/search/build-index") as Promise<{
      status: string;
      message: string;
    }>,

  // Job Queue
  getJobs: () =>
    get("/admin/jobs") as Promise<import("#lib/types.ts").AllJobsResponse>,

  triggerJob: (jobType: string) =>
    post(`/admin/jobs/${jobType}`, {}) as Promise<{
      status: string;
      job_type: string;
    }>,

  stopJob: (jobType: string) =>
    del(`/admin/jobs/${jobType}`) as Promise<{
      status: string;
      job_type: string;
    }>,

  cancelBackfillResume: () =>
    del("/admin/jobs/metadata_backfill/resume") as Promise<{
      status: string;
    }>,

  // LLM Usage
  getLlmUsage: (period: string = "month", feature?: string) => {
    const params = new URLSearchParams({ period });
    if (feature) params.set("feature", feature);
    return get(`/admin/llm-usage?${params}`) as Promise<
      import("#lib/types.ts").LlmUsageResponse
    >;
  },

  // Book Reports
  getReports: (resolved: boolean = false) =>
    get(`/admin/reports?resolved=${resolved}`) as Promise<
      import("#lib/types.ts").BookReport[]
    >,

  resolveReport: (reportId: string) =>
    put(`/admin/reports/${reportId}/resolve`, {}),
};
