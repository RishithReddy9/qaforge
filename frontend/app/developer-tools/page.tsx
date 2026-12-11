import { redirect } from "next/navigation";

// Developer tools is now part of Reports. This keeps old links and bookmarks working.
export default function DeveloperTools() {
  redirect("/reports");
}
