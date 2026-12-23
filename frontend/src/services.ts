// 1.2.119: the user's own free key at Zernio (Instagram, TikTok) or Upload-Post (Facebook). Never the key itself:
// the app only ever says whether there is one.
import { req } from "./api";
import type { T } from "./i18n";
import { TARGET_NAME, type Social } from "./multipost";

export type ServiceName = "zernio" | "uploadpost";
export interface ServicePlatform {
  connected: boolean;
  account: string | null;
  id: string | null;
  why: string | null;
  choices: { id: string; name: string }[];
}
export interface ServiceView {
  service: ServiceName;
  name: string;
  has_key: boolean;
  platforms: Partial<Record<Social, ServicePlatform>>;
  left: { left: number; total: number | null } | null;
  problem: string | null;
  links: Record<"signup" | "connect" | "keys" | "privacy" | "terms", string>;
}

const S = (s: ServiceName) => `/api/services/${s}`;
export const servicesApi = {
  list: () => req<Record<ServiceName, ServiceView>>("GET", "/api/services"),
  check: (s: ServiceName, key?: string) => req<ServiceView>("POST", `${S(s)}/check`, key === undefined ? {} : { key }),
  pick: (s: ServiceName, platform: Social, account: string) => req<ServiceView>("POST", `${S(s)}/pick`, { platform, account }),
  forget: (s: ServiceName) => req<ServiceView>("DELETE", S(s)),
};

/** Why a clip didn't go by itself, in one or two plain sentences. */
export function whyText(t: T, code: string | null | undefined, service: string, p?: Social): string {
  const key = `svc.why_${code}`;
  const vars = { service, name: p ? TARGET_NAME[p] : service };
  const s = t(key, vars);
  return s === key ? t("svc.why_refused", vars) : s;
}
