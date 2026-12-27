/** Your own picture, checked and made small in the browser before it is stored.
 * The file you chose is only read. */
import { ApiError } from "../api";

const LIMIT = 5 * 1024 ** 2;
const WIDTH = 1200;

export const pictureUrl = (project: string, name: string) =>
  `/api/v1/projects/${project}/cover/picture/${name}`;

async function resize(file: File): Promise<Blob> {
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type))
    throw new Error("Use a PNG, JPEG or WebP picture.");
  if (file.size > LIMIT) throw new Error("That picture is over 5 MB.");
  const image = await createImageBitmap(file).catch(() => {
    throw new Error("That picture cannot be read. It may be damaged.");
  });
  if (image.width * image.height > 50_000_000)
    throw new Error("That picture has too many pixels.");
  const scale = Math.min(1, WIDTH / image.width, WIDTH / image.height);
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(image.width * scale));
  canvas.height = Math.max(1, Math.round(image.height * scale));
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  const small = await new Promise<Blob | null>((done) =>
    canvas.toBlob(done, "image/webp", 0.85),
  );
  if (!small) throw new Error("That picture cannot be resized.");
  return small;
}

export async function storePicture(
  project: string,
  file: File,
): Promise<string> {
  const response = await fetch(`/api/v1/projects/${project}/cover/picture`, {
    method: "POST",
    headers: { "X-FinThesis": "studio" },
    body: await resize(file),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new ApiError(
      problem?.detail ?? "Studio could not save that picture.",
      response.status,
    );
  }
  return response.json();
}
