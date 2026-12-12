import posthog from "posthog-js";

// Runs once in the browser before the app becomes interactive (Next.js 15.3+).
// The project key is public by design; localhost is skipped so dev traffic stays out of analytics.
const KEY = "phc_zKeVKiZxcVY7EqdFSRWzEk87iLLyN3YdoKDqVWz6iM8N";
const local = ["localhost", "127.0.0.1"].includes(location.hostname);

if (!local) {
  posthog.init(KEY, {
    api_host: "https://us.i.posthog.com",
    person_profiles: "identified_only",
    capture_pageview: "history_change", // also tracks SPA route changes
    capture_pageleave: true,
    respect_dnt: true,
  });
  posthog.register({ product: "content-corpus" });
}
