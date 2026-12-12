import { redirect } from "next/navigation";

// V41: the household page is home. The investment report lives at /invest.
export default function Home() {
  redirect("/finance");
}
