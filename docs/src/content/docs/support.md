---
title: Support
description: Where to get help with BeePub, what to include in a report, and answers to common questions.
---

## Get help

Questions, bug reports and suggestions are all welcome, in English or Chinese:

- **GitHub**: open an issue at
  [github.com/oalieno/beepub/issues](https://github.com/oalieno/beepub/issues).
  Issues are public, so leave out your server's address and anything else you
  would not want others to read.
- **Email**: [support@beepub.app](mailto:support@beepub.app), if you have no GitHub
  account or would rather not write in public.

Either way, never send passwords or API keys.

### What to include

- What you did, what you expected, and what happened instead
- The BeePub version, shown on **Admin → Settings**
- The browser or device, and whether it happens in the app, a browser or both
- For a book that looks wrong, the format and, if it can be shared freely, the
  file. Do not attach books under copyright.

For a server problem, add the end of its log:

```bash
docker compose logs --tail 200 backend
```

## Common questions

### I forgot my password

An admin of your server can set a new one under **Admin → Users**. BeePub runs
on servers we have no access to, so we cannot reset it for you.

### The app cannot connect to my server

- Open the same address in the browser of that device. If it does not open
  there, the problem is the network or the server, not the app.
- Enter the whole address, with the port if there is one.
- An `http://` address works on your local network only: an IP address such as
  `http://192.168.1.10`, or a name that ends in `.local`. From outside, use
  an `https://` address; see [Reverse proxy](/reverse-proxy/).
- When iOS asks whether BeePub may access your local network, allow it. If you
  refused before, turn it on in the settings of iOS, under Privacy & Security →
  Local Network.
- `localhost` means the device itself. Use the server's own address or domain.

### The app says the server or the app needs an update

The app and the server have version numbers of their own, and each works with a
range of the other's. The message says which of the two is too old and what it
needs. A server is updated by whoever manages it; see
[Update](/install/#update). The app is updated in the App Store. Until then,
downloaded books can be read on the device.

### Can I use the app without a server?

Yes. Choose **This device** and add books from Files or an OPDS catalog. They
are kept on the device; see
[The app without a server](/e-readers/#the-app-without-a-server). The app is not
on the App Store yet.

### How do I delete my account and data?

Your account is on the BeePub server you use, so ask its admin to delete it
under **Admin → Users**. If you run the server yourself, you can also remove
all of its data. Books kept on the device are deleted from its shelf, or all at
once by deleting the app.

The [privacy policy](/privacy/) lists what is stored where.
