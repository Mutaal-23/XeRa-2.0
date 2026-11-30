/**
 * The lease that keeps one tab — and only one — speaking.
 *
 * Run with `npm test` (Node's built-in runner, no extra dependency).
 */
import assert from "node:assert/strict";
import test from "node:test";

import { LEASE_STALE_MS, leaseIsStale } from "../src/lib/playbackLease.ts";

test("a heartbeat lease expires only after the stale window", () => {
  const now = 1_000_000;
  assert.equal(leaseIsStale(now - (LEASE_STALE_MS - 1), now), false);
  assert.equal(leaseIsStale(now - LEASE_STALE_MS, now), false);
  assert.equal(leaseIsStale(now - (LEASE_STALE_MS + 1), now), true);
});

test("a released or unreadable lease is stale, so a crashed tab cannot hold it", () => {
  const now = 1_000_000;
  // A tab that released writes at = 0; a tab that crashed stops writing.
  assert.equal(leaseIsStale(0, now), true);
  assert.equal(leaseIsStale(Number.NaN, now), true);
  assert.equal(leaseIsStale(now, now), false);
});
