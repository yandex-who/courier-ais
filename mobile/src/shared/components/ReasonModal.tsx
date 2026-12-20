import React, { useState } from "react";
import { Modal, StyleSheet, Text, TextInput, View } from "react-native";
import { reasonSchema } from "../validation";
import BigButton from "./BigButton";
import { colors } from "../theme";

type Props = {
  visible: boolean;
  title: string;
  confirmLabel: string;
  busy?: boolean;
  /** Ошибка запроса: показывается в самом диалоге, введённый текст не теряется */
  error?: string | null;
  onConfirm: (reason: string) => void;
  onCancel: () => void;
};

/** Диалог с обязательным текстовым полем (отказ от заказа; так же пригодится для отмены). */
export default function ReasonModal({ visible, title, confirmLabel, busy, error: serverError, onConfirm, onCancel }: Props) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const close = () => {
    setText("");
    setError(null);
    onCancel();
  };

  const submit = () => {
    const parsed = reasonSchema.safeParse(text);
    if (!parsed.success) return setError(parsed.error.issues[0]?.message ?? "Укажите причину");
    setError(null);
    onConfirm(parsed.data); // пустая причина до сети не доходит
  };

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={close}>
      <View style={s.backdrop}>
        <View style={s.card}>
          <Text style={s.title}>{title}</Text>
          <TextInput
            style={[s.input, error ? s.inputError : null]}
            placeholder="Комментарий"
            multiline
            maxLength={500}
            value={text}
            onChangeText={setText}
          />
          {error ? <Text style={s.error}>{error}</Text> : null}
          {!error && serverError ? <Text style={s.error}>{serverError}</Text> : null}
          <BigButton title={confirmLabel} kind="danger" onPress={submit} loading={busy} />
          <BigButton title="Назад" kind="secondary" onPress={close} disabled={busy} />
        </View>
      </View>
    </Modal>
  );
}

const s = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: colors.overlay, justifyContent: "center", padding: 24 },
  card: { backgroundColor: colors.bg, borderRadius: 16, padding: 16, gap: 12 },
  title: { fontSize: 18, fontWeight: "700" },
  input: { borderWidth: 1, borderColor: colors.border, borderRadius: 8, padding: 12, minHeight: 80, textAlignVertical: "top" },
  inputError: { borderWidth: 2 },
  error: { color: colors.text, fontWeight: "700" },
});
