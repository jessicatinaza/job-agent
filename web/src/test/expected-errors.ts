/** An error a test throws on purpose, to check that it escapes instead of being caught and shown. */
export const ESCAPES_ON_PURPOSE = "Expected test error: onAdded failed after a successful save";

type RejectionListener = (reason: unknown) => void;
type UnhandledRejections = {
  on(event: "unhandledRejection", listener: RejectionListener): void;
  off(event: "unhandledRejection", listener: RejectionListener): void;
};

/** Node's process, typed only for this. Tests run in Node; the front end has no @types/node on purpose. */
export const nodeProcess = (globalThis as unknown as { process: UnhandledRejections }).process;
