"use client";

import { useEffect, useState } from "react";
import Image from "next/image";
import QRCode from "qrcode";

import { AccountField, FormAlert } from "@/components/account/form-controls";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { Locale } from "@/i18n/config";
import type { Messages } from "@/i18n/messages";
import { CloudApiError, cloudAccount, type CloudMfaStatus } from "@/lib/cloud";

/** 控制台的「安全」分区：TOTP 自选开启、恢复码、关闭。 */
export function DashboardSecurity({
  locale,
  copy,
}: {
  locale: Locale;
  copy: Messages["dashboard"];
}) {
  const [status, setStatus] = useState<CloudMfaStatus | null>(null);
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [password, setPassword] = useState("");
  const [qr, setQr] = useState("");
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [loading, setLoading] = useState(true);

  const fail = (failure: unknown) =>
    setError(failure instanceof CloudApiError ? failure.text(locale) : copy.mfaFailed);

  const refresh = async () => {
    try {
      setStatus(await cloudAccount.mfaStatus());
      setError("");
    } catch (failure) {
      setError(failure instanceof CloudApiError ? failure.text(locale) : copy.mfaLoadFailed);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect -- 数据在 async 请求返回后才写入,不是同步级联渲染
    void refresh();
    // refresh 只依赖稳定的 client 与 locale 文案；首屏读取一次即可。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const startSetup = async () => {
    if (status?.has_password && !password.trim()) {
      setError(copy.mfaPasswordRequired);
      return;
    }
    setBusy("setup");
    setError("");
    try {
      const started = await cloudAccount.setupMfa(password);
      setSetup(started);
      setQr(await QRCode.toDataURL(started.otpauth_uri, { width: 190, margin: 1 }));
    } catch (failure) {
      fail(failure);
    } finally {
      setBusy("");
    }
  };

  const enable = async () => {
    if (!code.trim()) {
      setError(copy.mfaCodeRequired);
      return;
    }
    setBusy("enable");
    setError("");
    try {
      const result = await cloudAccount.enableMfa(code.trim());
      setCodes(result.recovery_codes);
      setStatus((current) => ({ available: current?.available ?? true, enabled: true, has_password: current?.has_password ?? false, recovery_codes_remaining: result.recovery_codes.length }));
      setSetup(null);
      setQr("");
      setCode("");
    } catch (failure) {
      fail(failure);
    } finally {
      setBusy("");
    }
  };

  const disable = async () => {
    if (!code.trim()) {
      setError(copy.mfaCodeRequired);
      return;
    }
    setBusy("disable");
    setError("");
    try {
      await cloudAccount.disableMfa(code.trim());
      setStatus((current) => ({ available: current?.available ?? true, enabled: false, has_password: current?.has_password ?? false, recovery_codes_remaining: 0 }));
      setCodes([]);
      setCode("");
    } catch (failure) {
      fail(failure);
    } finally {
      setBusy("");
    }
  };

  const regenerate = async () => {
    if (!code.trim()) {
      setError(copy.mfaCodeRequired);
      return;
    }
    setBusy("recovery");
    setError("");
    try {
      const result = await cloudAccount.regenerateMfaRecoveryCodes(code.trim());
      setCodes(result.recovery_codes);
      setStatus((current) =>
        current ? { ...current, recovery_codes_remaining: result.recovery_codes.length } : current,
      );
      setCode("");
    } catch (failure) {
      fail(failure);
    } finally {
      setBusy("");
    }
  };

  return (
    <Card className="bg-card/60 ring-border">
      <CardHeader className="flex flex-row items-start justify-between gap-3">
        <div className="min-w-0">
          <CardTitle id="dashboard-security">{copy.mfaTitle}</CardTitle>
          <CardDescription>{copy.mfaLede}</CardDescription>
        </div>
        {!loading && status && (
          <Badge variant={status.enabled ? "default" : "secondary"}>
            {status.enabled ? copy.mfaOn : copy.mfaOff}
          </Badge>
        )}
      </CardHeader>

      <CardContent>
        {loading ? (
          <p className="m-0 text-sm text-muted-foreground">{copy.mfaLoading}</p>
        ) : (
          <div className="grid gap-4">
            {error && (
              <FormAlert id="dashboard-mfa-error" title={copy.mfaTitle}>
                {error}
              </FormAlert>
            )}

            {codes.length > 0 && (
              <div className="grid gap-3 rounded-xl border border-primary/30 bg-brand-soft px-4 py-4">
                <strong className="text-sm font-semibold">{copy.mfaRecoveryTitle}</strong>
                <p className="m-0 text-[13px] leading-6 text-muted-foreground">{copy.mfaRecoveryOnce}</p>
                <pre className="m-0 overflow-x-auto rounded-lg border border-border bg-card px-3 py-2.5 font-mono text-[13px] leading-6">
                  {codes.join("\n")}
                </pre>
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    type="button"
                    onClick={() => void navigator.clipboard.writeText(codes.join("\n")).catch(() => undefined)}
                  >
                    {copy.mfaCopy}
                  </Button>
                  <Button variant="ghost" size="sm" type="button" onClick={() => setCodes([])}>
                    {copy.mfaSaved}
                  </Button>
                </div>
              </div>
            )}

            {!status?.enabled && !setup && status?.available === true && (
              <div className="grid gap-3">
                {status.has_password && (
                  <AccountField
                    id="dashboard-mfa-current-password"
                    label={copy.passwordCurrent}
                    type="password"
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    className="h-9 rounded-md text-sm"
                  />
                )}
                <div>
                  <Button type="button" size="sm" onClick={() => void startSetup()} disabled={Boolean(busy)}>
                    {busy === "setup" ? copy.mfaStarting : copy.mfaEnable}
                  </Button>
                </div>
              </div>
            )}
            {status && status.available !== true && (
              <p className="m-0 text-[13px] leading-6 text-muted-foreground">{copy.mfaUnavailable}</p>
            )}

            {setup && (
              <div className="grid gap-4 rounded-xl border border-border p-4">
                <p className="m-0 text-[13px] leading-6 text-muted-foreground">{copy.mfaScan}</p>
                <div className="grid gap-4 sm:grid-cols-[190px_1fr]">
                  {qr && (
                    <Image
                      src={qr}
                      alt={copy.mfaQrAlt}
                      width={190}
                      height={190}
                      unoptimized
                      className="rounded-lg border border-border bg-white p-1"
                    />
                  )}
                  <div className="grid content-start gap-3">
                    <div className="min-w-0">
                      <p className="m-0 text-xs font-medium text-muted-foreground">{copy.mfaSecret}</p>
                      <code className="mt-1 block font-mono text-[13px] [overflow-wrap:anywhere]">{setup.secret}</code>
                    </div>
                    <AccountField
                      id="dashboard-mfa-setup-code"
                      label={copy.mfaCode}
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      value={code}
                      onChange={(event) => setCode(event.target.value)}
                      className="h-9 rounded-md font-mono text-sm"
                    />
                    <div className="flex flex-wrap gap-2">
                      <Button type="button" size="sm" onClick={() => void enable()} disabled={busy === "enable"}>
                        {busy === "enable" ? copy.mfaStarting : copy.mfaConfirm}
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          setSetup(null);
                          setQr("");
                          setCode("");
                          setPassword("");
                          setError("");
                        }}
                      >
                        {copy.mfaCancel}
                      </Button>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {status?.enabled && (
              <div className="grid gap-4 border-t border-border pt-4">
                <p className="m-0 text-[13px] leading-6 text-muted-foreground">
                  {copy.mfaRecoveryRemaining.replace("{count}", String(status.recovery_codes_remaining))}
                </p>
                <AccountField
                  id="dashboard-mfa-code"
                  label={copy.mfaCode}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  value={code}
                  onChange={(event) => setCode(event.target.value)}
                  className="h-9 rounded-md font-mono text-sm"
                />
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void regenerate()}
                    disabled={Boolean(busy)}
                  >
                    {busy === "recovery" ? copy.mfaRegenerating : copy.mfaRegenerate}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void disable()}
                    disabled={Boolean(busy)}
                  >
                    {busy === "disable" ? copy.mfaDisabling : copy.mfaDisable}
                  </Button>
                </div>
                <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.mfaDisableHint}</p>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
