import React, { useState } from 'react';
import { Code, User, Github, Linkedin, Youtube, Instagram, MessageSquare, ExternalLink, FileText, Briefcase, Award, Clock, Users } from 'lucide-react';
import { TikTokIcon } from './components/TikTokIcon';
import { ProjectCard } from './components/ProjectCard';
import { CertificateCard } from './components/CertificateCard';
import { TechStack } from './components/TechStack';
import { CommentSection } from './components/CommentSection';
import { ContactForm } from './components/ContactForm';
import { Navigation } from './components/Navigation';
import { AIPoweredSection } from './components/AIPoweredSection';
import { motion } from 'framer-motion';

function App() {
  const [activeTab, setActiveTab] = useState('projects');
  
  const sentence = {
    hidden: { opacity: 1 },
    visible: {
      opacity: 1,
      transition: {
        staggerChildren: 0.04,
      },
    },
  };

  const letter = {
    hidden: { opacity: 0, y: 50 },
    visible: {
      opacity: 1,
      y: 0,
    },
  };

  const subtitleSentence = {
    hidden: { opacity: 1 },
    visible: {
      opacity: 1,
      transition: {
        delay: 1.5,
        staggerChildren: 0.1,
      },
    },
  };

  const title = "Senior Software Engineer";
  const subtitle = "Transforming ideas into exceptional digital experiences";

  return (
    <div className="min-h-screen bg-gray-900 text-gray-300">
      <Navigation />
      
      {/* Hero Section */}
      <div id="home" className="relative min-h-screen flex items-center justify-center overflow-hidden">
        <div className="absolute inset-0 bg-gradient-to-br from-purple-900 via-blue-900 to-black opacity-50" />
        <div className="relative z-10 text-center max-w-4xl mx-auto px-4">
          <motion.h1 
            variants={sentence}
            initial="hidden"
            animate="visible"
            className="text-6xl font-bold mb-6 bg-clip-text text-transparent bg-gradient-to-r from-purple-400 via-pink-500 to-red-500 animate-gradient"
          >
            {title.split("").map((char, index) => (
              <motion.span key={index} variants={letter}>
                {char}
              </motion.span>
            ))}
          </motion.h1>
          <motion.p 
            variants={subtitleSentence}
            initial="hidden"
            animate="visible"
            className="text-xl text-gray-300 mb-8"
          >
            {subtitle.split(" ").map((word, index) => (
              <motion.span key={index} variants={letter} className="inline-block mr-2">
                {word}
              </motion.span>
            ))}
          </motion.p>
          
          <div className="flex gap-8 justify-center mb-12">
            <div className="flex flex-col items-center">
              <Clock className="w-12 h-12 text-purple-400 mb-2" />
              <span className="text-2xl font-bold text-gray-100">3.7</span>
              <span className="text-gray-400">Years Experience ⚡️</span>
            </div>
            <div className="flex flex-col items-center">
              <Briefcase className="w-12 h-12 text-blue-400 mb-2" />
              <span className="text-2xl font-bold text-gray-100">50+</span>
              <span className="text-gray-400">Projects Completed 🚀</span>
            </div>
            <div className="flex flex-col items-center">
              <Users className="w-12 h-12 text-pink-400 mb-2" />
              <span className="text-2xl font-bold text-gray-100">30+</span>
              <span className="text-gray-400">Happy Clients 😊</span>
            </div>
          </div>

          <div className="flex gap-4 justify-center">
            <motion.button
              whileHover={{ scale: 1.05, y: -5 }}
              whileTap={{ scale: 0.95 }}
              className="px-8 py-3 bg-purple-600 rounded-lg hover:bg-purple-700 transition-colors flex items-center gap-2"
              transition={{ type: 'spring', stiffness: 300 }}
            >
              <FileText className="w-5 h-5" />
              Download Resume
            </motion.button>
            <motion.button
              whileHover={{ scale: 1.05, y: -5 }}
              whileTap={{ scale: 0.95 }}
              className="px-8 py-3 glass-card rounded-lg flex items-center gap-2"
              transition={{ type: 'spring', stiffness: 300 }}
            >
              <Award className="w-5 h-5" />
              View Achievements
            </motion.button>
          </div>
        </div>
      </div>

      {/* About Section */}
      <section id="about" className="py-20 px-4 md:px-8 bg-[#0a051c]/50">
        <div className="max-w-6xl mx-auto">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            className="text-center mb-12"
          >
            <h2 className="text-4xl font-bold mb-12">About Me 👨‍💻</h2>
          </motion.div>
          <div className="grid md:grid-cols-3 md:grid-rows-2 gap-8">
            <motion.div
              className="md:col-span-2 md:row-span-2 glass-card p-8 rounded-xl flex flex-col justify-center"
              initial={{ opacity: 0, y: 50 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5 }}
            >
              <h2 className="text-3xl font-bold mb-4">Indrajith</h2>
              <p className="text-lg text-gray-300 leading-relaxed">
                A results-driven Senior Software Engineer with 3.7 years of hands-on experience in designing, developing, and deploying high-performance web applications. Proven expertise in leveraging cutting-edge technologies including <strong>React, Angular, GenAI, and LLMs</strong> to build innovative solutions. Passionate about creating seamless user experiences and writing clean, scalable code. A collaborative team player with a strong track record of delivering projects on time and exceeding expectations.
              </p>
            </motion.div>
            <motion.div
              className="glass-card p-6 rounded-xl"
              initial={{ opacity: 0, y: 50 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5, delay: 0.2 }}
            >
              <h3 className="text-xl font-bold mb-2 text-purple-400">Frontend Expertise</h3>
              <p className="text-gray-300">Building responsive and performant UIs with React & Angular.</p>
            </motion.div>
            <motion.div
              className="glass-card p-6 rounded-xl"
              initial={{ opacity: 0, y: 50 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5, delay: 0.3 }}
            >
              <h3 className="text-xl font-bold mb-2 text-green-400">GenAI & LLM</h3>
              <p className="text-gray-300">Developing intelligent applications with Generative AI and Large Language Models.</p>
            </motion.div>
             <motion.div
              className="glass-card p-6 rounded-xl"
              initial={{ opacity: 0, y: 50 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.5, delay: 0.4 }}
            >
              <h3 className="text-xl font-bold mb-2 text-blue-400">Team Leadership</h3>
              <p className="text-gray-300">Leading and mentoring teams to success in fast-paced environments.</p>
            </motion.div>
          </div>
        </div>
      </section>

      {/* Portfolio Section */}
      <section id="portfolio" className="py-20 px-4 md:px-8 bg-gray-800/20">
        <div className="max-w-6xl mx-auto">
          <div className="flex gap-4 mb-12 justify-center">
            <motion.button
              onClick={() => setActiveTab('projects')}
              className={`px-6 py-2 rounded-lg transition-colors ${
                activeTab === 'projects' ? 'bg-purple-600' : 'glass-card'
              }`}
              whileHover={{ y: -5 }}
              transition={{ type: 'spring', stiffness: 300 }}
            >
              Projects 📁
            </motion.button>
            <motion.button
              onClick={() => setActiveTab('certificates')}
              className={`px-6 py-2 rounded-lg transition-colors ${
                activeTab === 'certificates' ? 'bg-purple-600' : 'glass-card'
              }`}
              whileHover={{ y: -5 }}
              transition={{ type: 'spring', stiffness: 300 }}
            >
              Certificates 📜
            </motion.button>
            <motion.button
              onClick={() => setActiveTab('tech')}
              className={`px-6 py-2 rounded-lg transition-colors ${
                activeTab === 'tech' ? 'bg-purple-600' : 'glass-card'
              }`}
              whileHover={{ y: -5 }}
              transition={{ type: 'spring', stiffness: 300 }}
            >
              Tech Stack 🛠️
            </motion.button>
          </div>

          {activeTab === 'projects' && (
            <div className="grid md:grid-cols-2 gap-8">
              <ProjectCard
                title="Enterprise Dashboard"
                description="Led development of a high-performance analytics dashboard handling 1M+ daily users"
                image="https://images.unsplash.com/photo-1551288049-bebda4e38f71"
                index={0}
              />
              <ProjectCard
                title="E-commerce Platform"
                description="Built a scalable e-commerce solution with 99.9% uptime and 2s load time"
                image="https://images.unsplash.com/photo-1557821552-17105176677c"
                index={1}
              />
              <ProjectCard
                title="Aritmatika Solver"
                description="Mobile-first arithmetic problem solver with 100k+ monthly users"
                image="https://images.unsplash.com/photo-1635070041078-e363dbe005cb"
                index={2}
              />
              <ProjectCard
                title="AutoChat-Discord"
                description="Automated Discord chat interface with advanced AI integration"
                image="https://images.unsplash.com/photo-1614680376573-df3480f0c6ff"
                index={3}
              />
            </div>
          )}

          {activeTab === 'certificates' && <CertificateCard />}
          {activeTab === 'tech' && <TechStack />}
        </div>
      </section>

      <AIPoweredSection />

      {/* Contact Section */}
      <section id="contact" className="py-20 px-4 md:px-8">
        <div className="max-w-6xl mx-auto">
          <h2 className="text-4xl font-bold mb-12 text-center">Get in Touch 📬</h2>
          <div className="grid md:grid-cols-2 gap-12">
            <ContactForm />
            <div>
              <div className="flex gap-6 justify-center mb-12">
                <a href="#" className="text-gray-400 hover:text-gray-100 transition-colors">
                  <Linkedin className="w-8 h-8" />
                </a>
                <a href="#" className="text-gray-400 hover:text-gray-100 transition-colors">
                  <Github className="w-8 h-8" />
                </a>
                <a href="#" className="text-gray-400 hover:text-gray-100 transition-colors">
                  <Youtube className="w-8 h-8" />
                </a>
                <a href="#" className="text-gray-400 hover:text-gray-100 transition-colors">
                  <TikTokIcon className="w-8 h-8" />
                </a>
                <a href="#" className="text-gray-400 hover:text-gray-100 transition-colors">
                  <Instagram className="w-8 h-8" />
                </a>
              </div>
              <CommentSection />
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}

export default App;