import React, { useState, useEffect } from 'react';
import { motion } from 'framer-motion';
import { Bot } from 'lucide-react';

const greetings = [
  "Hello there! I see you're interested in my creator's work. Let me show you something cool.",
  "Welcome! I am a custom AI assistant built to showcase my creator's skills in GenAI.",
  "Greetings, human! I can help you find the perfect project or tell you more about my creator."
];

export const AIPoweredSection: React.FC = () => {
  const [greeting, setGreeting] = useState('');
  const [greetingIndex, setGreetingIndex] = useState(0);

  useEffect(() => {
    const interval = setInterval(() => {
      setGreetingIndex((prevIndex) => (prevIndex + 1) % greetings.length);
    }, 5000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    let currentText = '';
    let i = 0;
    const typingInterval = setInterval(() => {
      if (i < greetings[greetingIndex].length) {
        currentText += greetings[greetingIndex].charAt(i);
        setGreeting(currentText);
        i++;
      } else {
        clearInterval(typingInterval);
      }
    }, 50);
    return () => clearInterval(typingInterval);
  }, [greetingIndex]);

  return (
    <section id="ai-section" className="py-20 px-4 md:px-8">
      <div className="max-w-4xl mx-auto text-center">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          className="inline-block mb-8"
        >
          <div className="flex items-center gap-4 bg-purple-600/10 border border-purple-600/30 rounded-full px-6 py-3">
            <Bot className="w-8 h-8 text-purple-400" />
            <h2 className="text-3xl font-bold bg-clip-text text-transparent bg-gradient-to-r from-purple-400 to-pink-500">
              AI-Powered Assistant
            </h2>
          </div>
        </motion.div>
        <motion.p
          className="text-xl text-gray-300 mb-8 h-20"
        >
          {greeting}
        </motion.p>
        <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{delay: 0.5}}
        >
            <motion.button
              whileHover={{ scale: 1.05 }}
              whileTap={{ scale: 0.95 }}
              className="px-8 py-3 glass-card rounded-lg flex items-center gap-2 mx-auto"
            >
              Ask me a question
            </motion.button>
        </motion.div>
      </div>
    </section>
  );
};
