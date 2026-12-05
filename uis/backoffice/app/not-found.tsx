import Link from "next/link";

import T from "@/components/t";

export default function NotFound() {
  return (
    <main>
      <h1><T k="shell.notFound.title" /></h1>
      <p><T k="shell.notFound.body" /></p>
      <Link href="/"><T k="shell.notFound.back" /></Link>
    </main>
  );
}
