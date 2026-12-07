import '@testing-library/jest-dom/vitest';
import { afterEach } from 'vitest';
import { cleanup, configure } from '@testing-library/react';

// vitest runs without globals, so testing-library's auto-cleanup is not wired; do it here.
afterEach(() => {
  cleanup();
});

// A backstop, not the fix: screens against the mock API settle in milliseconds
// (see mockApp.ts), but a bare findBy*/waitFor gets 1 s by default, and a machine
// running several suites at once can stall one render past that.
configure({ asyncUtilTimeout: 5000 });
