import { Suspense } from "react";

import { SsoCallback } from "@/components/auth/SsoCallback";

export default function SsoCallbackPage() {
  return (
    <Suspense>
      <SsoCallback />
    </Suspense>
  );
}
