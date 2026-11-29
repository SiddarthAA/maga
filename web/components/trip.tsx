"use client";
// A booked ride, the same on every surface (chat, Recent, her page): the trip, the OTP big, ETA, and Cancel ride.
import { useState } from "react";
import { Car, LoaderCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cancelRide, placeName, tripOf, type Task } from "@/lib/maga";

/** A fare as '₹142', from a number or a string that has digits; "" otherwise. */
export const fare = (f: unknown) => (typeof f === "number" ? `₹${f}` : typeof f === "string" && /\d/.test(f) ? (/₹/.test(f) ? f : `₹${f}`) : "");

export function TripCard({ t, name, onChanged }: { t: Task; name: string; onChanged: () => void }) {
  const trip = tripOf(t) ?? {};
  const [ask, setAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const place = placeName(trip.place) || "the drop";
  const cancel = async () => {
    setBusy(true); setErr("");
    const ok = await cancelRide(t.id);
    setBusy(false); setAsk(false);
    if (!ok) setErr("Couldn't start cancelling. Try again, or ask Maga in the chat.");
    onChanged();
  };
  if (t.state === "ride_cancelled") return (
    <div className="rounded-2xl border border-border bg-background px-4 py-3">
      <p className="font-medium">Ride cancelled</p>
      <p className="text-[14px] text-muted-foreground">{typeof t.result === "string" ? t.result : `${name}'s ride to ${place} is cancelled. Maga told ${name}.`}</p>
    </div>
  );
  const otp = trip.otp != null && String(trip.otp).trim();
  return (
    <div className="rounded-2xl border border-primary/50 bg-good-bg p-4 shadow-[var(--glow)]" aria-live="polite">
      <div className="flex items-start gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground"><Car className="size-4" aria-hidden /></span>
        <div className="min-w-0 flex-1">
          <p className="text-[16px] font-semibold text-good">Booked</p>
          <p className="text-[15px]">{[trip.vehicle || "Ride", `to ${place}`].join(" ")}{fare(trip.fare) && <span className="text-muted-foreground">, {fare(trip.fare)}</span>}</p>
          {(trip.driver || trip.plate || trip.eta) && (
            <p className="mt-0.5 text-[14px] text-muted-foreground">{[trip.driver, trip.plate && <span key="p" className="tnum font-medium text-foreground">{trip.plate}</span>, trip.eta && `arriving in ${trip.eta}`].filter(Boolean).flatMap((x, i) => (i ? [", ", x] : [x]))}</p>
          )}
        </div>
      </div>
      <div className="mt-3 rounded-xl bg-background px-4 py-3 ring-1 ring-border">
        {otp ? <>
          <p className="tnum font-display text-[44px] leading-none tracking-[0.12em]" aria-label={`OTP ${otp.split("").join(" ")}`}>{otp}</p>
          <p className="mt-1 text-[13px] text-muted-foreground">OTP: {name} tells the driver this. Maga read it to {name === "Appa" ? "him" : "her"} slowly.</p>
        </> : <p className="flex items-center gap-2 text-[14px] text-muted-foreground"><LoaderCircle className="size-4 animate-spin text-primary" aria-hidden />Waiting for the OTP from the app…</p>}
      </div>
      {t.state === "booked" && (ask ? (
        <div role="alertdialog" aria-label="Cancel the ride?" className="mt-3 rounded-xl bg-background p-3 ring-1 ring-bad/40">
          <p className="text-[15px] font-medium">Cancel {name}&rsquo;s ride to {place}?</p>
          <p className="text-[13px] text-muted-foreground">Maga cancels it in the app and tells {name}. If there&rsquo;s a fee, it asks first.</p>
          <div className="mt-3 flex justify-end gap-2">
            <Button variant="outline" disabled={busy} onClick={() => setAsk(false)}>Keep the ride</Button>
            <Button variant="destructive" disabled={busy} onClick={cancel}>{busy ? "Cancelling…" : "Cancel ride"}</Button>
          </div>
        </div>
      ) : (
        <div className="mt-3 flex justify-end">
          <Button variant="outline" size="sm" className="rounded-full hover:bg-bad-bg hover:text-bad" onClick={() => setAsk(true)}>Cancel ride</Button>
        </div>
      ))}
      {err && <p role="alert" className="mt-2 text-[14px] text-bad">{err}</p>}
    </div>
  );
}
