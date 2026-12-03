# Reporting a security problem

If you have found a security problem in s0ma, thank you. Please tell us
privately, before anyone else.

s0ma is open source under the [Apache 2.0 license](LICENSE), and reading,
installing, or testing it on your own machine needs nothing from us.

## Report it privately

**First choice: GitHub's private vulnerability reporting.** On the
repository's **Security** tab, choose **Report a vulnerability**:

<https://github.com/kn0w-thyself/s0ma/security/advisories/new>

It keeps everything in one private thread and credits you automatically.

**Second choice: email**
[security@kn0wthyself.ai](mailto:security@kn0wthyself.ai). A person reads it.
Use it if you would rather not use GitHub or cannot reach the repository.

**Please do not open a public issue**, discussion, or pull request for anything
that could be used against somebody before it is fixed. Not sure it counts?
Tell us privately anyway. No harm done if it is not.

Our machine-readable contact file is at
<https://kn0wthyself.ai/.well-known/security.txt>.

## What to include

Whatever you have helps: what you found and where, how to reproduce it, what
somebody could do with it, your versions (`s0ma doctor` prints them, with paths
you can trim), and how you would like to be credited.

Please leave out passwords, tokens, and other secrets, along with anything from
your project you would not want us to have. We do not need your source code to
fix a bug in ours.

## What to expect, and when

s0ma has one maintainer, so you will hear from a person. These are commitments
to answer, not a service-level agreement:

- **We acknowledge your report within 3 working days.**
- **We give you an assessment within 10 working days**: whether we agree it is
  a security problem, how serious it is, and what we will do. If we disagree,
  we say why.
- **We tell you when it is fixed**, and in which release.
- **We ask you to hold the details private until a fix is out, or for 90 days
  from your report, whichever comes first.** If we need longer, we will come
  back to you and say why.
- **We credit you by the name you choose**, or not at all.

If anything will take a while, we will say so rather than go quiet.

## There is no bounty program

We do not pay for reports. We offer a quick, human answer, credit if you want
it, and our thanks.

## Which versions get fixes

**The newest release.** s0ma is pre-1.0 and its four packages ship one version
together, so a fix goes out in a new release, not back into an older one.
Updating is the supported way to get it. [How releases work](docs/RELEASING.md)
explains the versioning.

## What is in scope

- **The four packages**: `s0ma-lang-core`, `s0ma-lang-dsl`, `s0ma-lang-mcp`,
  and `s0ma-lang-studi0`.
- **The launcher, the Claude Code plugin, and the Claude Desktop extension**,
  which start s0ma for a coding agent and keep it current. Their code is under
  [`integrations/`](integrations).

## What is not

- **Denial of service by volume**, and scanner output with no demonstrated
  impact. Slowness under load is welcome as an ordinary bug.
- **Social engineering, phishing, and physical access.**
- **Services we buy rather than build.** Report those to the company that runs
  them, and tell us too. We will follow up.
- **Findings that need an attacker already on the machine**, with
  administrator or root access, or able to act as the person using s0ma.

## Safe harbor

We welcome good-faith security research. If you research in good faith and as
this page asks, we will not bring or support legal action against you over your
research, and if somebody else does, we will say so publicly.

Good faith looks like this:

- Use your own installations and your own data.
- Leave other people's data alone. Please do not read, change, or delete it.
- Stop once you have shown the problem exists.
- Take care not to degrade anything other people rely on.
- Give us a reasonable chance to fix it before you tell the world.

Unsure about something? Drop us a line; we appreciate our community's feedback,
especially when it comes to security research.

## What s0ma does on your machine

Four facts people ask about first. Each is held by a test or a gate, written up
in [what s0ma trusts](docs/trust-model.md).

- **Nothing about your project is sent anywhere**, not even by the check for a
  newer version.
  ([every connection s0ma can make](docs/trust-model.md#every-connection-s0ma-can-make))
- **Nothing asks a server for permission before s0ma runs.** There is no check
  before it starts and nothing that switches it off. No part of s0ma contacts
  anything you did not ask it to.
  ([what never happens](docs/trust-model.md#what-never-happens))
- **Feedback is the only thing that sends your words to us**, and only after
  you approve the exact report. Silence is no, and no flag skips the question.
  ([feedback](docs/trust-model.md#feedback-nothing-leaves-without-you))
- **The viewer listens only to your own machine.** `s0ma studi0` binds
  loopback, answers only `GET`, and writes nothing in response. The optional
  HTTP view of a project's self-model is different, and the reasons are set out
  there.
  ([what listens, and to whom](docs/trust-model.md#what-listens-and-to-whom))

## Elsewhere

- [Contributing to s0ma](CONTRIBUTING.md): how to ask a question or report an
  ordinary bug.
- [Code of conduct](CODE_OF_CONDUCT.md).
- [What s0ma trusts](docs/trust-model.md): the full account, with its proofs.
