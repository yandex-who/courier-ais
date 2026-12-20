import React, { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Alert, Button, ScrollView, StyleSheet, Switch, Text, View } from "react-native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";
import { Control, Controller, useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { RootStackParamList } from "../../App";
import { api, Schemas } from "../shared/api";
import { ApiError } from "../shared/api/client";
import BigButton from "../shared/components/BigButton";
import Field from "../shared/components/Field";
import Segmented from "../shared/components/Segmented";
import { fmtRub, SIZE_LABEL } from "../shared/domain";
import { colors } from "../shared/theme";
import { orderFormSchema, parseWeight } from "../shared/validation";

type Props = NativeStackScreenProps<RootStackParamList, "OrderForm">;

type Quote =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ok"; data: Schemas["OrderQuoteResponse"] }
  | { state: "error"; message: string };

type FormValues = z.input<typeof orderFormSchema>; // что вводят в поля (вес строкой)
type FormOutput = z.output<typeof orderFormSchema>; // что уходит после валидации (вес числом)

const SIZES = (["S", "M", "L"] as const).map((v) => ({ value: v, label: v }));
const QUOTE_DELAY_MS = 700;

const DEFAULT_VALUES: FormValues = {
  pickup: "",
  dropoff: "",
  size: "M",
  weight: "",
  fragile: false,
  recipientName: "",
  recipientPhone: "+7",
  comment: "",
};

// Если адрес не менялся, отправляем его вместе с координатами — геокодер не нужен
const addressFor = (text: string, original?: Schemas["Address"]): Schemas["AddressInput"] =>
  original && original.text === text
    ? { text, lat: original.lat, lon: original.lon, extra: original.extra }
    : { text };

function quoteMessage(e: unknown): string {
  if (e instanceof ApiError && e.status === 422) return "Адрес не найден — проверьте написание";
  if (e instanceof ApiError && e.status === 503) return "Расчёт стоимости сейчас недоступен";
  return e instanceof Error ? e.message : "Не удалось рассчитать стоимость";
}

type TextFieldName = "pickup" | "dropoff" | "weight" | "recipientName" | "recipientPhone" | "comment";

/** Текстовое поле формы, подключённое к react-hook-form */
function FormField({
  control,
  name,
  label,
  error,
  ...input
}: {
  control: Control<FormValues, unknown, FormOutput>;
  name: TextFieldName;
  label: string;
  error?: string;
} & Omit<React.ComponentProps<typeof Field>, "label" | "error" | "value" | "onChangeText">) {
  return (
    <Controller
      control={control}
      name={name}
      render={({ field }) => (
        <Field label={label} value={field.value} onChangeText={field.onChange} onBlur={field.onBlur} error={error} {...input} />
      )}
    />
  );
}

/** Форма заказа: создание (без params) и изменение (params.id). */
export default function OrderFormScreen({ navigation, route }: Props) {
  const editId = route.params?.id;

  const [original, setOriginal] = useState<Schemas["OrderResponse"] | null>(null);
  const [initLoading, setInitLoading] = useState(!!editId);
  const [initError, setInitError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [quote, setQuote] = useState<Quote>({ state: "idle" });
  const submitting = useRef(false); // защита от двойного нажатия до того, как перерисуется isSubmitting

  const {
    control,
    handleSubmit,
    reset,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<FormValues, unknown, FormOutput>({
    resolver: zodResolver(orderFormSchema),
    defaultValues: DEFAULT_VALUES,
  });

  const pickup = watch("pickup");
  const dropoff = watch("dropoff");
  const size = watch("size");
  const weight = watch("weight");
  const fragile = watch("fragile");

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
      reset({
        pickup: o.pickup.text,
        dropoff: o.dropoff.text,
        size: o.parcel.size,
        weight: String(o.parcel.weight_kg).replace(".", ","),
        fragile: !!o.parcel.fragile,
        recipientName: o.recipient.name,
        recipientPhone: o.recipient.phone,
        comment: o.comment ?? "",
      });
    } catch (e) {
      setInitError(e instanceof Error ? e.message : "Не удалось загрузить заказ");
    } finally {
      setInitLoading(false);
    }
  }, [editId, reset]);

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

  const submit = handleSubmit(async (v) => {
    if (submitting.current) return;
    submitting.current = true;
    setFormError(null);

    const body: Schemas["CreateOrderRequest"] = {
      pickup: addressFor(v.pickup, original?.pickup),
      dropoff: addressFor(v.dropoff, original?.dropoff),
      // габариты и прочее, что в форме не редактируется, сохраняем как было
      parcel: { ...(original?.parcel ?? {}), weight_kg: v.weight, size: v.size, fragile: v.fragile },
      recipient: { ...(original?.recipient ?? {}), name: v.recipientName, phone: v.recipientPhone },
      comment: v.comment || null,
    };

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
    }
  });

  if (initLoading) return <ActivityIndicator style={{ marginTop: 40 }} />;
  if (initError) {
    return (
      <View style={s.center}>
        <Text>{initError}</Text>
        <Button color={colors.text} title="Повторить" onPress={() => void loadOriginal()} />
      </View>
    );
  }

  return (
    <ScrollView contentContainerStyle={s.container} keyboardShouldPersistTaps="handled">
      <FormField control={control} name="pickup" label="Откуда (адрес забора)" autoCapitalize="sentences" error={errors.pickup?.message} />
      <FormField control={control} name="dropoff" label="Куда (адрес доставки)" autoCapitalize="sentences" error={errors.dropoff?.message} />

      <Controller
        control={control}
        name="size"
        render={({ field }) => (
          <Segmented label={`Размер посылки: ${SIZE_LABEL[field.value]}`} options={SIZES} value={field.value} onChange={field.onChange} />
        )}
      />
      <FormField control={control} name="weight" label="Вес, кг (от 0,1 до 30)" keyboardType="decimal-pad" error={errors.weight?.message} />
      <Controller
        control={control}
        name="fragile"
        render={({ field }) => (
          <View style={s.switchRow}>
            <Text>Хрупкое</Text>
            <Switch value={field.value} onValueChange={field.onChange} trackColor={{ false: colors.line, true: colors.text }} thumbColor={colors.bg} />
          </View>
        )}
      />

      <FormField control={control} name="recipientName" label="Имя получателя" autoCapitalize="words" error={errors.recipientName?.message} />
      <FormField control={control} name="recipientPhone" label="Телефон получателя" keyboardType="phone-pad" error={errors.recipientPhone?.message} />
      <FormField
        control={control}
        name="comment"
        label="Комментарий курьеру (необязательно)"
        multiline
        autoCapitalize="sentences"
        error={errors.comment?.message}
      />

      <View style={s.quote}>
        {quote.state === "idle" ? <Text style={s.quoteHint}>Стоимость и время появятся, когда заполнены адреса и вес</Text> : null}
        {quote.state === "loading" ? <ActivityIndicator /> : null}
        {quote.state === "ok" ? (
          <>
            <Text style={s.quotePrice}>{fmtRub(quote.data.price_rub)}</Text>
            <Text style={s.quoteHint}>
              ≈ {quote.data.distance_km.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} км, доставка около{" "}
              {quote.data.eta_minutes} мин
            </Text>
          </>
        ) : null}
        {quote.state === "error" ? <Text style={s.error}>{quote.message}</Text> : null}
      </View>

      {formError ? <Text style={s.error}>{formError}</Text> : null}
      <BigButton
        title={editId ? "Сохранить изменения" : "Создать заказ"}
        loading={isSubmitting}
        onPress={() => void submit()}
      />
    </ScrollView>
  );
}

const s = StyleSheet.create({
  container: { padding: 16, gap: 12 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12 },
  switchRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingVertical: 4 },
  quote: { borderWidth: 1, borderColor: colors.line, borderRadius: 12, padding: 14, gap: 4, alignItems: "center", minHeight: 64, justifyContent: "center" },
  quotePrice: { fontSize: 24, fontWeight: "700" },
  quoteHint: { color: colors.textMuted, textAlign: "center" },
  error: { color: colors.text, fontWeight: "700" },
});
