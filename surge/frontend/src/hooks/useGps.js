import { useEffect, useState } from "react";

export const GOOD_ACCURACY_M = 50;
export const MAX_ACCURACY_M = 100;
const WEAK_AFTER_MS = 20000;

export default function useGps(active) {
  const [position, setPosition] = useState(null);
  const [geoError, setGeoError] = useState("");
  const [allowWeak, setAllowWeak] = useState(false);

  useEffect(() => {
    if (!active) {
      setPosition(null);
      setGeoError("");
      setAllowWeak(false);
      return undefined;
    }
    setPosition(null);
    setGeoError("");
    setAllowWeak(false);
    if (!navigator.geolocation) {
      setGeoError("This browser cannot read your location.");
      return undefined;
    }
    const watchId = navigator.geolocation.watchPosition(
      (result) => {
        setGeoError("");
        setPosition({
          lat: result.coords.latitude,
          lng: result.coords.longitude,
          accuracy: result.coords.accuracy,
        });
      },
      (error) => {
        setGeoError(
          error.code === error.PERMISSION_DENIED
            ? "Location permission was denied. Allow location access and try again."
            : "Your location is not available. Move somewhere open and try again.",
        );
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
    );
    return () => navigator.geolocation.clearWatch(watchId);
  }, [active]);

  useEffect(() => {
    if (!active) return undefined;
    const timer = setTimeout(() => setAllowWeak(true), WEAK_AFTER_MS);
    return () => clearTimeout(timer);
  }, [active]);

  const accuracy = position ? position.accuracy : null;
  const ready =
    position !== null &&
    (accuracy <= GOOD_ACCURACY_M ||
      (allowWeak && accuracy <= MAX_ACCURACY_M));

  return { position, geoError, allowWeak, ready };
}
