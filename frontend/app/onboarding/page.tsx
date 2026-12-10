import { redirect } from "next/navigation";

// Application onboarding is now step 4 of Setup. This keeps old links and bookmarks working.
export default function Onboarding() {
  redirect("/connections#describe");
}
