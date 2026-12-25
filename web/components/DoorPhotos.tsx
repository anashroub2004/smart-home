"use client";

import { useDoorPhoto } from "@/lib/home";
import { clock } from "@/lib/format";

function DoorPhoto({ id }: { id: string }) {
  const { data, loading, error } = useDoorPhoto(id);
  return (
    <figure className="door-photo">
      {data?.jpg
        // eslint-disable-next-line @next/next/no-img-element
        ? <img src={`data:image/jpeg;base64,${data.jpg}`} alt={`Front door at ${clock(data.at)}`} />
        : <div>{loading ? <span className="spin" /> : error ? "Could not load the photo" : "This photo is not kept any more"}</div>}
      {data && <figcaption className="num">{clock(data.at)}</figcaption>}
    </figure>
  );
}

/** Photos the camera took at the door. They are loaded only when this is on the screen. */
export function DoorPhotos({ ids }: { ids: string[] }) {
  return <div className="door-photos">{ids.slice(0, 3).map((id) => <DoorPhoto key={id} id={id} />)}</div>;
}
