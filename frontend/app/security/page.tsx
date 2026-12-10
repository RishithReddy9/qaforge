import { redirect } from "next/navigation";

// Security is now part of Governance & security. This keeps old links and bookmarks working.
export default function Security() {
  redirect("/governance#access");
}
