import { homedir } from "node:os";

import { eraseLeftGuests } from "./browser";
import { smokeSettings } from "./kit";

// Last line of defence of a smoke run: a guest a check opened and did not
// erase (afterAll never ran: a crash, a kill) is erased with her own saved
// session (browser.keepGuestSession), only if that session is still that id
// and the API calls it a guest. The summary is written after this, so it
// says whether she is gone.
export default async function teardown() {
  const { baseURL, runDir, channel } = smokeSettings(process.env, { home: homedir(), now: new Date() });
  await eraseLeftGuests({ baseURL, runDir, channel });
}
