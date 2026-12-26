import Overview from "../Overview";
import { Suspense } from "react";

export default function Page() {
  return <Suspense fallback={<div role="status">Loading monitors…</div>}>
    <Overview monitoring />
  </Suspense>;
}
