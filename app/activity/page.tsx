import { ActivityApp } from "@/components/activity/ActivityApp";
import { MotionProvider } from "@/components/motion-provider";

export default function DiscordActivityPage() {
  return (
    <MotionProvider>
      <ActivityApp />
    </MotionProvider>
  );
}
