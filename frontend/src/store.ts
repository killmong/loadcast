// What you picked and typed on each page, kept while you move between pages (Zustand).
//
// Page stores are also saved in sessionStorage, so a page reload keeps them too. sessionStorage belongs to this
// browser tab only and is emptied when the tab closes. The stores are tied to the signed-in address: signing out,
// or another person signing in on the same tab, empties them.
import { create, type StoreApi, type UseBoundStore } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import type { Job } from "./api";

type Patch<T> = Partial<T> | ((s: T) => Partial<T>);
type PageStore<T> = T & { set: (p: Patch<T>) => void; reset: () => void };

const allStores: UseBoundStore<StoreApi<PageStore<any>>>[] = [];

/** A store for one page. `memoryOnly` keys survive page switches but are not written to sessionStorage. */
function pageStore<T extends object>(name: string, initial: T, memoryOnly: (keyof T)[] = []) {
  const store = create<PageStore<T>>()(
    persist(
      (set) => ({
        ...initial,
        set: (p: Patch<T>) => set(p as any),
        reset: () => set({ ...initial } as any),
      }),
      {
        name: "lc-" + name,
        storage: createJSONStorage(() => sessionStorage),
        partialize: (s) =>
          Object.fromEntries(
            Object.entries(s).filter(([k, v]) => typeof v !== "function" && !memoryOnly.includes(k as keyof T)),
          ) as any,
      },
    ),
  );
  allStores.push(store as any);
  return store;
}

// ------------------------------------------------------------------ Send emails
export type Attachment = { id: string; name: string; size: number };

export type Audience = "carriers" | "customers" | "follow_up";

export type Preview = {
  campaign: string;
  audience: Audience;
  notes: string[];
  n_held: number;
  port: string;
  services: string[];
  template: string;
  total: number;
  will_send: number;
  later: number;
  n_unsub: number;
  n_bad: number;
  n_done: number;
  sent_today: number;
  cap: number;
  minutes: number;
  subject: string;
  preview_html: string;
  sample_to: string;
  attachments: string[];
  problems: string[];
  recipients: { email: string; name: string; ports: string; services: string; status: string }[];
};

export const useSendStore = pageStore(
  "send",
  {
    audience: "carriers" as Audience,
    portQuery: "",
    port: "",
    groups: [] as string[],
    fuCampaign: "",
    fuDays: "3",
    fuSkip: true,
    picked: [] as string[],
    template: "",
    subject: "",
    values: {} as Record<string, string>,
    signature: true,
    attachments: [] as Attachment[],
    campaign: "",
    limit: "",
    resend: false,
    preview: null as Preview | null,
  },
  ["preview"],
);

// ------------------------------------------------------------------ Carrier list
export type CarrierCheck = {
  upload_id: string;
  filename: string;
  kind: string;
  ports: number;
  rows: number;
  unique_emails: number;
  services: Record<string, number>;
  port_list: { name: string; count: number }[];
  bad_count: number;
  bad_examples: string[];
  no_port: number;
  needs_port: boolean;
  skipped_sheets: string[];
  new_rows: number;
  new_ports: string[];
  current: { rows: number; unique_emails: number; ports: number };
  excluded: number;
};

export const useCarriersStore = pageStore("carriers", {
  q: "",
  one: { email: "", port: "", service: "", name: "" },
  check: null as CarrierCheck | null,
  checkPort: "",
});

// ------------------------------------------------------------------ Customer list
export type SheetCheck = {
  sheet: string;
  group: string;
  on: boolean;
  emails: number;
  with_company: number;
  with_name: number;
  dnd: number;
  bad: number;
  excluded: number;
  exists: boolean;
  warnings: string[];
  sample: { email: string; name: string; company: string; city: string }[];
};
export type CustomerCheck = {
  upload_id: string;
  filename: string;
  sheets: SheetCheck[];
  skipped: string[];
  current: { rows: number; unique_emails: number; groups: number };
};

export const useCustomersStore = pageStore("customers", {
  q: "",
  group: "",
  one: { email: "", group: "", name: "", company: "", city: "" },
  check: null as CustomerCheck | null,
  addDnd: true,
});

// ------------------------------------------------------------------ Templates: an unsaved edit
export const useTemplatesStore = pageStore("templates", {
  /** the template that was open last, so coming back to the page opens it again */
  last: "",
  /** which template the draft belongs to: a name, "__signature__", or "" for a new one */
  key: null as string | null,
  name: "",
  subject: "",
  body: "",
});

// ------------------------------------------------------------------ smaller pages
export const useListsStore = pageStore("lists", { text: "", filter: "" });
export const useHistoryStore = pageStore("history", { open: "" });
export const useAdminStore = pageStore("admin", { emails: "", note: "" });

// ------------------------------------------------------------------ the running send, seen from every page
type JobState = { job: Job | null; setJob: (j: Job | null) => void };
export const useJobStore = create<JobState>()((set) => ({ job: null, setJob: (job) => set({ job }) }));

// ------------------------------------------------------------------ layout (kept in this browser)
type UiState = { collapsed: boolean; mobileOpen: boolean; toggleCollapsed: () => void; setMobileOpen: (v: boolean) => void };
export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      collapsed: false,
      mobileOpen: false,
      toggleCollapsed: () => set((s) => ({ collapsed: !s.collapsed })),
      setMobileOpen: (mobileOpen) => set({ mobileOpen }),
    }),
    { name: "lc-ui", partialize: (s) => ({ collapsed: s.collapsed }) },
  ),
);

// ------------------------------------------------------------------ whose data this is
const OWNER_KEY = "lc-owner";

/** Empty every page store (sign-out, or a different person signed in on this tab). */
export function resetStores() {
  for (const s of allStores) s.getState().reset();
  useJobStore.getState().setJob(null);
  sessionStorage.removeItem(OWNER_KEY);
}

/** Call once the signed-in user is known: keeps the stores only if they belong to this person. */
export function bindStoresTo(email: string) {
  if (sessionStorage.getItem(OWNER_KEY) === email) return;
  resetStores();
  sessionStorage.setItem(OWNER_KEY, email);
}
