import type { Metadata } from "next";
import { auth } from "@/lib/auth";
import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";

import { ConsultaRecorder } from "@/components/consulta-recorder";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "consulta.record" });
  return { title: t("title") };
}

export default async function GrabarConsultaPage({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  const session = await auth();
  if (!session) redirect(`/${locale}/signin`);

  // The account, for the device draft: a visit kept on a shared phone is
  // offered back to the account that recorded it and to no other
  // (lib/consulta-draft DraftMeta.accountId).
  const accountId = (session.user as { id?: string } | undefined)?.id ?? null;

  return (
    <main className="mx-auto max-w-lg px-4 py-6 sm:px-6 sm:py-10">
      <ConsultaRecorder accountId={accountId} />
    </main>
  );
}
