import Terminal from "@/components/terminal/Terminal";

// Next 15+ hands params in as a Promise.
export default async function TerminalPage({
  params,
}: {
  params: Promise<{ symbol: string }>;
}) {
  const { symbol } = await params;
  return <Terminal initial={symbol} />;
}
