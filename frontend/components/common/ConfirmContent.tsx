import type { ReactNode } from "react";

import { ErrorAlert } from "@/components/common/ErrorAlert";
import {
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";

/**
 * The inside of a confirmation; `children` are its buttons. The one that acts is a plain button,
 * not an AlertDialogAction, so the dialog stays open until it's done.
 */
export function ConfirmContent({
  title,
  description,
  error,
  footerClassName,
  children,
}: {
  title: string;
  description: ReactNode;
  /** Why the last try failed. */
  error?: string | null;
  footerClassName?: string;
  children: ReactNode;
}) {
  return (
    <AlertDialogContent>
      <AlertDialogHeader>
        <AlertDialogTitle>{title}</AlertDialogTitle>
        <AlertDialogDescription>{description}</AlertDialogDescription>
      </AlertDialogHeader>
      {error && <ErrorAlert>{error}</ErrorAlert>}
      <AlertDialogFooter className={footerClassName}>{children}</AlertDialogFooter>
    </AlertDialogContent>
  );
}
