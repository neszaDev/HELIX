import "server-only";

import { cache } from "react";

import type { components } from "./api/schema";
import { serverApi } from "./api/server";

export type Me = components["schemas"]["MeOut"];

/** The signed-in user and org, read once per request. A dead session redirects to /login. */
export const getSession = cache(() => serverApi<Me>("/auth/me"));
