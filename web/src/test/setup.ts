import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(cleanup); // unmount rendered components between tests
