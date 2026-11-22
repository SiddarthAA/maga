import { Suspense } from "react";
import { Detail } from "./detail";

// The shell's sidebar reads the pathname outside Suspense, so a family-made expert (an unknown param) renders at request time.
export const instant = false;
export const generateStaticParams = () => ["health", "ride", "youtube"].map((name) => ({ name }));

export default function ExpertPage() {
  return <Suspense><Detail /></Suspense>;
}
