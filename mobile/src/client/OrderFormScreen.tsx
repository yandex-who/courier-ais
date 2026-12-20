import React, { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Alert, Button, ScrollView, StyleSheet, Switch, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { RootStackParamList } from "../../App";
import { api } from "../shared/api";
import { ApiError } from "../shared/api/client";
import type { AddressInput, AddressOut, CreateOrderRequest, OrderFull, OrderQuote, ParcelSize } from "../shared/api/types";
import BigButton from "../shared/components/BigButton";
import Field from "../shared/components/Field";
import Segmented from "../shared/components/Segmented";
import { fmtRub, SIZE_LABEL } from "../shared/domain";
import { fieldErrors, orderFormSchema, parseWeight } from "../shared/validation";

type Props = NativeStackScreenProps<RootStackParamList, "OrderForm">;

type Quote =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ok"; data: OrderQuote }
  | { state: "error"; message: string };

const SIZES = (["S", "M", "L"] as const).map((v) => ({ value: v, label: v }));
const QUOTE_DELAY_MS = 700;

// Если адрес не менялся, отправляем его вместе с координатами — геокодер не нужен
const addressFor = (text: string, original?: AddressOut): AddressInput =>
  original && original.text === text ? { text, lat: original.lat, lon: original.lon, extra: original.extra } : { text };

function quoteMessage(e: unknown): string {
  if (e instanceof ApiError && e.status === 422) return "Адрес не найден — проверьте написание";
  if (e instanceof ApiError && e.status === 503) return "Расчёт стоимости сейчас недоступен";
  return e instanceof Error ? e.message : "Не удалось рассчитать стоимость";
}

/** Форма заказа: создание (без params) и изменение (params.id). */
export default function OrderFormScreen({ navigation, route }: Props) {
  const editId = route.params?.id;

  const [original, setOriginal] = useState<OrderFull | null>(null);
  const [initLoading, setInitLoading] = useState(!!editId);
  const [initError, setInitError] = useState<string | null>(null);

  const [pickup, setPickup] = useState("");
  const [dropoff, setDropoff] = useState("");
  const [size, setSize] = useState<ParcelSize>("M");
  const [weight, setWeight] = useState("");
  const [fragile, setFragile] = useState(false);
  const [recipientName, setRecipientName] = useState("");
  const [recipientPhone, setRecipientPhone] = useState("+7");
  const [comment, setComment] = useState("");

  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false); // защита от двойного нажатия до того, как перерисуется busy
  const [quote, setQuote] = useState<Quote>({ state: "idle" });

  useEffect(() => {
    navigation.setOptions({ title: editId ? `Изменить заказ №${editId}` : "Новый заказ" });
  }, [navigation, editId]);

  // --- режим изменения: подгружаем текущие данные заказа ---
  const loadOriginal = React.useCallback(async () => {
    if (!editId) return;
    setInitLoading(true);
    setInitError(null);
    try {
      const o = await api.order(editId);
      setOriginal(o);
      setPickup(o.pickup.text);
      setDropoff(o.dropoff.text);
      setSize(o.parcel.size ?? "M");
      setWeight(String(o.parcel.weight_kg).replace(".", ","));
      setFragile(!!o.parcel.fragile);
      setRecipientName(o.recipient.name);
      setRecipientPhone(o.recipient.phone);
      setComment(o.comment ?? "");
    } catch (e) {
      setInitError(e instanceof Error ? e.message : "Не удалось загрузить заказ");
    } finally {
      setInitLoading(false);
    }
  }, [editId]);

  useEffect(() => {
    void loadOriginal();
  }, [loadOriginal]);

  // --- предпросмотр стоимости и времени: после паузы в наборе, если адреса и вес заполнены верно ---
  const seq = useRef(0);
  useEffect(() => {
    const w = parseWeight(weight);
    const p = pickup.trim();
    const d = dropoff.trim();
    const my = ++seq.current;
    if (!p || !d || w === null || initLoading) {
      setQuote({ state: "idle" });
      return;
    }
    setQuote({ state: "loading" });
    const timer = setTimeout(async () => {
      try {
        const data = await api.quote({
          pickup: addressFor(p, original?.pickup),
          dropoff: addressFor(d, original?.dropoff),
          parcel: { ...(original?.parcel ?? {}), weight_kg: w, size, fragile },
        });
        if (seq.current === my) setQuote({ state: "ok", data });
      } catch (e) {
        if (seq.current === my) setQuote({ state: "error", message: quoteMessage(e) });
      }
    }, QUOTE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [pickup, dropoff, size, weight, fragile, original, initLoading]);

  const submit = async () => {
    if (submitting.current) return;
    setFormError(null);
    const parsed = orderFormSchema.safeParse({
      pickup, dropoff, size, weight, fragile, recipientName, recipientPhone, comment,
    });
    if (!parsed.success) return setErrors(fieldErrors(parsed.error.issues)); // плохой ввод до сети не доходит
    setErrors({});
    const v = parsed.data;

    const body: CreateOrderRequest = {
      pickup: addressFor(v.pickup, original?.pickup),
      dropoff: addressFor(v.dropoff, original?.dropoff),
      // габариты и прочее, что в форме не редактируется, сохраняем как было
      parcel: { ...(original?.parcel ?? {}), weight_kg: v.weight, size: v.size, fragile: v.fragile },
      recipient: { ...(original?.recipient ?? {}), name: v.recipientName, phone: v.recipientPhone },
      comment: v.comment || null,
    };

    submitting.current = true;
    setBusy(true);
    try {
      if (editId) {
        await api.updateOrder(editId, body);
        navigation.goBack(); // карточка перезагрузится при возврате
      } else {
        const created = await api.createOrder(body);
        navigation.replace("Order", { id: created.id });
      }
    } catch (e) {
      if (editId && e instanceof ApiError && e.status === 409) {
        Alert.alert("Изменить нельзя", "Курьер уже забрал заказ, изменить его больше нельзя.", [
          { text: "К заказу", onPress: () => navigation.goBack() },
        ]);
      } else if (e instanceof ApiError && e.status === 422) {
        setFormError("Адрес не найден или данные неверны — проверьте адреса и поля формы");
      } else if (e instanceof ApiError && e.status === 503) {
        setFormError("Сервис адресов временно недоступен, попробуйте чуть позже");
      } else {
        setFormError(e instanceof Error ? e.message : "Не удалось сохранить заказ");
      }
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };

  if (initLoading) return <ActivityIndicator style={{ marginTop: 40 }} />;
  if (initError) {
    return (
      <View style={s.center}>
        <Text>{initError}</Text>
        <Button title="Повторить" onPress={() => void loadOriginal()} />
      </View>
    );
  }

  return (
    <ScrollView contentContainerStyle={s.container} keyboardShouldPersistTaps="handled">
      <Field label="Откуда (адрес забора)" value={pickup} onChangeText={setPickup} autoCapitalize="sentences" error={errors.pickup} />
      <Field label="Куда (адрес доставки)" value={dropoff} onChangeText={setDropoff} autoCapitalize="sentences" error={errors.dropoff} />

      <Segmented
        label={`Размер посылки: ${SIZE_LABEL[size]}`}
        options={SIZES}
        value={size}
        onChange={setSize}
      />
      <Field label="Вес, кг (от 0,1 до 30)" keyboardType="decimal-pad" value={weight} onChangeText={setWeight} error={errors.weight} />
      <View style={s.switchRow}>
        <Text>Хрупкое</Text>
        <Switch value={fragile} onValueChange={setFragile} trackColor={{ false: "#ccc", true: "#111" }} thumbColor="#fff" />
      </View>

      <Field label="Имя получателя" value={recipientName} onChangeText={setRecipientName} autoCapitalize="words" error={errors.recipientName} />
      <Field label="Телефон получателя" keyboardType="phone-pad" value={recipientPhone} onChangeText={setRecipientPhone} error={errors.recipientPhone} />
      <Field label="Комментарий курьеру (необязательно)" value={comment} onChangeText={setComment} multiline autoCapitalize="sentences" error={errors.comment} />

      <View style={s.quote}>
        {quote.state === "idle" ? <Text style={s.quoteHint}>Стоимость и время появятся, когда заполнены адреса и вес</Text> : null}
        {quote.state === "loading" ? <ActivityIndicator /> : null}
        {quote.state === "ok" ? (
          <>
            <Text style={s.quotePrice}>{fmtRub(quote.data.price_rub)}</Text>
            <Text style={s.quoteHint}>
              ≈ {quote.data.distance_km.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} км, доставка около {quote.data.eta_minutes} мин
            </Text>
          </>
        ) : null}
        {quote.state === "error" ? <Text style={s.error}>{quote.message}</Text> : null}
      </View>

      {formError ? <Text style={s.error}>{formError}</Text> : null}
      <BigButton title={editId ? "Сохранить изменения" : "Создать заказ"} loading={busy} onPress={() => void submit()} />
    </ScrollView>
  );
}

const s = StyleSheet.create({
  container: { padding: 16, gap: 12 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  switchRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingVertical: 4 },
  quote: { borderWidth: 1, borderColor: "#ddd", borderRadius: 12, padding: 14, gap: 4, alignItems: "center", minHeight: 64, justifyContent: "center" },
  quotePrice: { fontSize: 24, fontWeight: "700" },
  quoteHint: { color: "#666", textAlign: "center" },
  error: { color: "crimson", fontWeight: "600" },
});
