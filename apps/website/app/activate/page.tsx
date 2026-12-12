import { permanentRedirect } from "next/navigation";

export default function ActivatePage() {
  permanentRedirect("/docs/quickstart#activation");
}
