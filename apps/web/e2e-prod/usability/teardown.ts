import { homedir } from "node:os";

import { eraseLeftGuests } from "../browser";
import { usabilitySettings } from "./kit";

// Last line of defence: a guest the run opened and did not erase (a crash, a
// timeout before 50 or the journey got there) is erased with its own saved
// session, and only if that session is still that id and the API calls it a
// guest (browser.eraseGuest). Never anything else. The same code as the
// smoke run's teardown (browser.eraseLeftGuests).
export default async function teardown() {
  const { baseURL, runDir, channel } = usabilitySettings(process.env, { home: homedir(), now: new Date() });
  await eraseLeftGuests({ baseURL, runDir, channel });
}
