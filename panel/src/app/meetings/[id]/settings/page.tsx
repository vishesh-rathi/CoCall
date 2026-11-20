import { MeetingSettings } from "@/components/MeetingSettings";

export default async function MeetingSettingsPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <MeetingSettings meetingId={id} />;
}
