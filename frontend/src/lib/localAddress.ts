/**
 * Which addresses the app itself may ask over plain http: those of the
 * local network, where a server rarely has a certificate. Everywhere else
 * it is https, so that a password never crosses the internet in the clear.
 *
 * iOS draws a similar line (NSAllowsLocalNetworking in Info.plist: names
 * without a dot, .local names, IP addresses). Public IP addresses are left
 * out here, and so are local names it would refuse, such as nas.lan.
 */

/** `hostname` as URL gives it: lower case, IPv4 in four parts, IPv6 in
 *  brackets. */
export function isLocalHost(hostname: string): boolean {
  if (hostname.startsWith("["))
    return /^\[(::1\]|f[cd][0-9a-f]{2}:|fe[89ab][0-9a-f]:)/.test(hostname);
  const ip = /^(\d+)\.(\d+)\.\d+\.\d+$/.exec(hostname);
  if (ip) {
    const [a, b] = [Number(ip[1]), Number(ip[2])];
    return (
      a === 10 ||
      a === 127 ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) ||
      (a === 169 && b === 254) ||
      // Carrier-grade NAT, which VPNs such as Tailscale hand out.
      (a === 100 && b >= 64 && b <= 127)
    );
  }
  return (
    hostname !== "" && (!hostname.includes(".") || hostname.endsWith(".local"))
  );
}

/** Whether the app may connect to `url` itself. */
export function appMayConnect(url: URL): boolean {
  return (
    url.protocol === "https:" ||
    (url.protocol === "http:" && isLocalHost(url.hostname))
  );
}
